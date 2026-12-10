"""Tests for a Slack channel set to mention mode while the default is free (#13855).

A channel in mention mode ALWAYS requires an explicit bot @mention, even when the
default mode is free. Wake checks (bot-authored thread, previously mentioned thread, active session)
still apply, so ongoing conversations are not cut off.
"""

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
        (
            "slack_bolt.adapter.socket_mode.async_handler",
            slack_bolt.adapter.socket_mode.async_handler,
        ),
        ("slack_sdk", slack_sdk),
        ("slack_sdk.web", slack_sdk.web),
        ("slack_sdk.web.async_client", slack_sdk.web.async_client),
    ]:
        sys.modules.setdefault(name, mod)


_ensure_slack_mock()

import plugins.platforms.slack.adapter as _slack_mod

_slack_mod.SLACK_AVAILABLE = True

from plugins.platforms.slack.adapter import SlackAdapter
from tests.gateway.channel_settings.helpers import configure

BOT_USER_ID = "U_BOT"
CHANNEL_ID = "C_FORCED"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch, tmp_path):
    monkeypatch.setattr(
        "gateway.platforms.base.DOCUMENT_CACHE_DIR", tmp_path / "doc_cache"
    )
    for var in (
        "SLACK_STRICT_MENTION",
        "SLACK_THREAD_REQUIRE_MENTION",
    ):
        monkeypatch.delenv(var, raising=False)


@pytest.fixture()
def adapter():
    config = PlatformConfig(enabled=True, token="xoxb-fake-token")
    a = SlackAdapter(config)
    a._app = MagicMock()
    a._app.client = AsyncMock()
    a._app.client.users_info = AsyncMock(
        return_value={
            "user": {
                "is_bot": False,
                "profile": {"display_name": "Test User"},
                "real_name": "Test User",
            }
        }
    )
    a._bot_user_id = BOT_USER_ID
    a._running = True
    a.handle_message = AsyncMock()
    a._fetch_thread_context = AsyncMock(return_value="")
    a._fetch_thread_parent_text = AsyncMock(return_value="")
    a._has_active_session_for_thread = MagicMock(return_value=False)
    return a


def _event(text, ts="100.000", thread_ts=None, channel=CHANNEL_ID):
    event = {
        "type": "message",
        "channel": channel,
        "channel_type": "channel",
        "user": "U_HUMAN",
        "text": text,
        "ts": ts,
    }
    if thread_ts is not None:
        event["thread_ts"] = thread_ts
    return event


# ---------------------------------------------------------------------------
# Routing behaviour
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_forced_channel_wake_checks_still_apply(adapter):
    """A previously mentioned thread still auto-follows in a forced channel."""
    configure("slack", mode="free")
    configure("slack", CHANNEL_ID, mode="mention")
    adapter._mentioned_threads.add("100.000")

    await adapter._handle_slack_message(
        _event("follow-up", ts="101.000", thread_ts="100.000")
    )

    adapter.handle_message.assert_called_once()




@pytest.mark.asyncio
async def test_forced_channel_ignores_an_unmentioned_message_while_other_channels_answer(adapter):
    configure("slack", mode="free")
    configure("slack", CHANNEL_ID, mode="mention")

    await adapter._handle_slack_message(_event("hello all", ts="200.000"))
    adapter.handle_message.assert_not_called()

    await adapter._handle_slack_message(_event("hello all", ts="201.000", channel="C_OTHER"))
    adapter.handle_message.assert_called_once()


@pytest.mark.asyncio
async def test_a_channel_on_no_old_list_answers_when_tagged_and_ignores_untagged_messages(adapter):
    await adapter._handle_slack_message(_event("hello all", ts="300.000", channel="C_GENERAL"))
    adapter.handle_message.assert_not_called()

    await adapter._handle_slack_message(_event(f"<@{BOT_USER_ID}> hello", ts="301.000", channel="C_GENERAL"))
    adapter.handle_message.assert_called_once()


@pytest.mark.asyncio
async def test_a_channel_that_is_not_enabled_ignores_even_a_tagged_message(adapter):
    configure("slack", "C_GENERAL", enabled=False)

    await adapter._handle_slack_message(_event(f"<@{BOT_USER_ID}> hello", ts="302.000", channel="C_GENERAL"))

    adapter.handle_message.assert_not_called()


@pytest.mark.asyncio
async def test_free_mode_answers_untagged_messages_and_applies_without_a_restart(adapter):
    await adapter._handle_slack_message(_event("hello all", ts="303.000", channel="C_GENERAL"))
    adapter.handle_message.assert_not_called()

    configure("slack", "C_GENERAL", mode="free")
    await adapter._handle_slack_message(_event("hello all", ts="304.000", channel="C_GENERAL"))

    adapter.handle_message.assert_called_once()


@pytest.mark.asyncio
async def test_a_workspace_specific_setting_applies_only_in_that_workspace(adapter):
    configure("slack", "C_GENERAL", space_id="T_ONE", mode="free")
    adapter.config.extra["strict_mention"] = False

    await adapter._handle_slack_message({**_event("hello all", ts="305.000", channel="C_GENERAL"), "team": "T_TWO"})
    adapter.handle_message.assert_not_called()

    await adapter._handle_slack_message({**_event("hello all", ts="306.000", channel="C_GENERAL"), "team": "T_ONE"})
    adapter.handle_message.assert_called_once()
