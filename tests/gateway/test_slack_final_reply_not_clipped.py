from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from gateway.config import Platform, PlatformConfig
from gateway.outbound.reply_filter import clean_outbound_text
from gateway.platforms.base import BasePlatformAdapter, SendResult
from gateway.platforms.event import MessageEvent, MessageType
from gateway.run import GatewayRunner
from gateway.session import SessionSource


def _reply(length: int) -> str:
    sentences = []
    n = 0
    while sum(len(s) + 1 for s in sentences) < length:
        n += 1
        sentences.append(f"Sentence number {n} explains one more part of the answer.")
    text = " ".join(sentences)[:length].rstrip()
    return text if text.endswith(".") else text[:-1] + "."


REPLIES = {1973: _reply(1973), 1497: _reply(1497)}


class _SlackAdapter(BasePlatformAdapter):
    def __init__(self):
        super().__init__(PlatformConfig(enabled=True, token="test"), Platform.SLACK)

    async def connect(self, *, is_reconnect: bool = False):
        return True

    async def disconnect(self):
        pass

    async def send(self, chat_id, content=None, **kwargs):
        return SendResult(success=True, message_id="1.1")

    async def get_chat_info(self, chat_id):
        return {"id": chat_id, "type": "channel"}


def _source():
    return SessionSource(platform=Platform.SLACK, chat_id="C0CN11X9UBT", chat_type="group", thread_id="1796802050.787909")


@pytest.fixture(autouse=True)
def _compact_replies_on(monkeypatch):
    monkeypatch.setattr("gateway.display_config.uses_compact_slack_replies", lambda *a, **k: True)


@pytest.mark.asyncio
@pytest.mark.parametrize("size", sorted(REPLIES))
async def test_final_reply_is_extracted_whole(size):
    event = MessageEvent(text="hi", message_type=MessageType.TEXT, source=_source(), message_id="1")

    extracted = await _SlackAdapter()._extract_response_content(
        REPLIES[size], event, "k", is_ephemeral_response=False)

    assert extracted.text_content == REPLIES[size]


@pytest.mark.asyncio
@pytest.mark.parametrize("size", sorted(REPLIES))
async def test_queued_final_reply_is_sent_whole(size):
    runner = object.__new__(GatewayRunner)
    adapter = SimpleNamespace(
        name="slack",
        extract_media=BasePlatformAdapter.extract_media,
        extract_images=BasePlatformAdapter.extract_images,
        extract_local_files=BasePlatformAdapter.extract_local_files,
        send=AsyncMock(return_value=SendResult(success=True, message_id="1.1")),
        send_multiple_images=AsyncMock(return_value=None),
    )

    await GatewayRunner._deliver_queued_first_response(
        runner, REPLIES[size], source=_source(), adapter=adapter, metadata={"thread_id": "1796802050.787909"},
        event_message_id="1")

    assert adapter.send.await_args.args[1] == REPLIES[size]


def test_outbound_filter_still_removes_internal_markers():
    cleaned = clean_outbound_text("Here is the answer.\n\nPal t_0123abcd internal record\nmore", Platform.SLACK)

    assert cleaned == "Here is the answer."
