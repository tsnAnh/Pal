import logging
import re
import sys
from unittest.mock import AsyncMock, MagicMock

import pytest

from gateway.config import PlatformConfig


def _ensure_slack_mock():
    if "slack_bolt" in sys.modules and hasattr(sys.modules["slack_bolt"], "__file__"):
        return
    slack_bolt = MagicMock()
    slack_bolt.async_app.AsyncApp = MagicMock
    slack_bolt.adapter.socket_mode.async_handler.AsyncSocketModeHandler = MagicMock
    slack_sdk = MagicMock()
    slack_sdk.web.async_client.AsyncWebClient = MagicMock
    for name, mod in [
        ("slack_bolt", slack_bolt),
        ("slack_bolt.async_app", slack_bolt.async_app),
        ("slack_bolt.adapter", slack_bolt.adapter),
        ("slack_bolt.adapter.socket_mode", slack_bolt.adapter.socket_mode),
        ("slack_bolt.adapter.socket_mode.async_handler", slack_bolt.adapter.socket_mode.async_handler),
        ("slack_sdk", slack_sdk),
        ("slack_sdk.web", slack_sdk.web),
        ("slack_sdk.web.async_client", slack_sdk.web.async_client),
    ]:
        sys.modules.setdefault(name, mod)


_ensure_slack_mock()

from plugins.platforms.slack import adapter as slack_adapter
from plugins.platforms.slack.adapter import SlackAdapter

THREAD = "1796802050.787909"
LIMIT = SlackAdapter.SEND_CHUNK_LENGTH


class _Response(dict):
    def __init__(self, status_code, body=None, headers=None):
        super().__init__(body or {})
        self.status_code = status_code
        self.data = dict(body or {})
        self.headers = headers or {}


def _api_error(status_code, code="", retry_after=None):
    headers = {"Retry-After": str(retry_after)} if retry_after is not None else {}
    exc = Exception(f"The request to the Slack API failed. (error: {code or status_code})")
    exc.response = _Response(status_code, {"ok": False, "error": code} if code else {}, headers)
    return exc


def _adapter(**extra):
    adapter = SlackAdapter(PlatformConfig(enabled=True, token="xoxb-fake", extra=extra))
    adapter._app = MagicMock()
    adapter._bot_user_id = "U_BOT"
    adapter._running = True
    client = AsyncMock()
    client.chat_postMessage = AsyncMock(return_value={"ok": True, "ts": "1.1"})
    adapter._get_client = lambda cid, team_id="": client
    return adapter, client


def _long_reply(sections=24):
    parts = ["# Status report", ""]
    for n in range(sections):
        parts += [
            f"## Section {n}",
            "",
            f"**Summary {n}**: " + ("detail " * 40).strip(),
            "",
            f"- **Item {n}a**: first point " + ("filler " * 12).strip(),
            f"- **Item {n}b**: second point " + ("filler " * 12).strip(),
            "",
        ]
    parts += ["| name | value |", "| --- | --- |", "| alpha | 1 |", "| beta | 2 |", ""]
    parts += ["FINAL-PARAGRAPH-MARKER"]
    return "\n".join(parts)


def _texts(client):
    return [c.kwargs["text"] for c in client.chat_postMessage.await_args_list]


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    sleep = AsyncMock()
    monkeypatch.setattr(slack_adapter.asyncio, "sleep", sleep)
    return sleep


@pytest.mark.asyncio
async def test_long_markdown_reply_arrives_complete_in_ordered_chunks_within_the_limit():
    adapter, client = _adapter()
    reply = _long_reply()
    assert len(reply) > 3 * LIMIT

    result = await adapter.send("C0CN11X9UBT", reply, metadata={"thread_id": THREAD})

    assert result.success
    texts = _texts(client)
    assert len(texts) > 1
    assert all(0 < len(t) <= LIMIT for t in texts)
    assert all(c.kwargs["thread_ts"] == THREAD for c in client.chat_postMessage.await_args_list)
    joined = "\n".join(texts)
    assert "FINAL-PARAGRAPH-MARKER" in texts[-1]
    positions = [joined.index(f"Section {n}") for n in range(24)]
    assert positions == sorted(positions)
    assert "**" not in joined
    assert "*Item 0a*" in joined


@pytest.mark.asyncio
async def test_code_fence_is_not_split_across_chunks():
    adapter, client = _adapter()
    fence = "```\n" + "\n".join(f"line {i} " + "x" * 60 for i in range(30)) + "\n```"
    assert len(fence) < LIMIT
    reply = "\n\n".join([("lead paragraph " * 120).strip(), fence, ("tail paragraph " * 120).strip()])
    assert len(reply) > LIMIT

    await adapter.send("C1", reply, metadata={"thread_id": THREAD})

    texts = _texts(client)
    assert len(texts) > 1
    assert all(t.count("```") % 2 == 0 for t in texts)
    assert sum(1 for t in texts if "line 0 " in t and "line 29 " in t) == 1


@pytest.mark.asyncio
async def test_invalid_blocks_falls_back_to_plain_text_and_logs_the_code(caplog):
    adapter, client = _adapter(rich_blocks=True)
    client.chat_postMessage = AsyncMock(
        side_effect=[_api_error(200, "invalid_blocks"), {"ok": True, "ts": "2.2"}])

    with caplog.at_level(logging.WARNING, logger=slack_adapter.logger.name):
        result = await adapter.send("C1", "**bold** reply\n\n- one\n- two", metadata={"thread_id": THREAD})

    assert result.success
    first, second = [c.kwargs for c in client.chat_postMessage.await_args_list]
    assert "blocks" in first and "blocks" not in second
    assert "*bold* reply" in second["text"]
    assert "invalid_blocks" in caplog.text


@pytest.mark.asyncio
async def test_rate_limited_chunk_is_retried_after_retry_after(_no_sleep):
    adapter, client = _adapter()
    client.chat_postMessage = AsyncMock(
        side_effect=[_api_error(429, "ratelimited", retry_after=7), {"ok": True, "ts": "3.3"}])

    result = await adapter.send("C1", "hello", metadata={"thread_id": THREAD})

    assert result.success
    assert client.chat_postMessage.await_count == 2
    _no_sleep.assert_awaited_once_with(7.0)


@pytest.mark.asyncio
async def test_server_error_is_retried_then_plain_text_fallback_delivers_the_chunk(caplog):
    adapter, client = _adapter()
    client.chat_postMessage = AsyncMock(
        side_effect=[_api_error(503)] * slack_adapter.SlackAdapter.SEND_ATTEMPTS
        + [{"ok": True, "ts": "4.4"}])

    with caplog.at_level(logging.ERROR, logger=slack_adapter.logger.name):
        result = await adapter.send("C1", "**keep me**", metadata={"thread_id": THREAD})

    assert result.success
    last = client.chat_postMessage.await_args_list[-1].kwargs
    assert last["mrkdwn"] is False
    assert "keep me" in last["text"]
    assert re.search(r"chat\.postMessage.*(503|failed)", caplog.text)


@pytest.mark.asyncio
async def test_chunk_that_fails_even_as_plain_text_is_reported_not_dropped(caplog):
    adapter, client = _adapter()
    client.chat_postMessage = AsyncMock(side_effect=_api_error(200, "channel_not_found"))

    with caplog.at_level(logging.ERROR, logger=slack_adapter.logger.name):
        result = await adapter.send("C1", "hello", metadata={"thread_id": THREAD})

    assert not result.success
    assert "channel_not_found" in caplog.text
