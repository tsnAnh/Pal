import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from gateway.config import Platform, PlatformConfig
from gateway.platforms.event import MessageEvent, MessageType, ProcessingOutcome
from gateway.response_filters import (
    SilenceMarkerStreamHold,
    is_intentional_silence_response,
    is_partial_silence_marker,
    silence_reaction,
    strip_trailing_silence_marker,
)
from gateway.session import SessionSource
from gateway.silent_reaction import react_to_silent_turn
from tests.gateway.test_gateway_silence_tokens import _runner


@pytest.mark.parametrize("text,emoji", [
    ("[SILENT] 👍", "👍"), ("NO_REPLY ❤️", "❤️"), ("[SILENT]\n🙏", "🙏"), ("  [SILENT]  👨‍👩‍👧  ", "👨‍👩‍👧"),
    ("[SILENT] 👍🏽", "👍🏽"),
])
def test_a_marker_with_one_emoji_is_silence_that_names_a_reaction(text, emoji):
    assert is_intentional_silence_response(text)
    assert silence_reaction(text) == emoji


@pytest.mark.parametrize("text", ["[SILENT]", "NO_REPLY", "silent"])
def test_a_bare_marker_is_silence_with_no_reaction(text):
    assert is_intentional_silence_response(text)
    assert silence_reaction(text) is None


@pytest.mark.parametrize("text", [
    "[SILENT] ok", "[SILENT] 👍 thanks", "Sure 👍", "👍", "[SILENT] 12", "[SILENT] " + "👍" * 17, "", None, 5,
])
def test_anything_else_is_a_reply(text):
    assert not is_intentional_silence_response(text)
    assert silence_reaction(text) is None


def test_a_reaction_after_a_real_reply_is_dropped_with_the_marker():
    assert strip_trailing_silence_marker("Done, it is booked.\n\n[SILENT] 👍") == "Done, it is booked."


def test_the_stream_never_shows_the_marker_or_its_emoji():
    hold = SilenceMarkerStreamHold()
    shown = "".join(hold.feed(piece) for piece in ("[SIL", "ENT]", " ", "👍"))
    assert shown + hold.finish() == ""
    assert is_partial_silence_marker("[SILENT] ")


def _source(**overrides):
    return SessionSource(**{"platform": Platform.TELEGRAM, "chat_id": "42", "chat_type": "dm", "user_id": "42", **overrides})


def _event(source=None, **overrides):
    return MessageEvent(text="thanks!", source=source or _source(), message_id="7", reply_expected=True, **overrides)


def _adapter(result):
    adapter = SimpleNamespace(react_to_message=AsyncMock(side_effect=result if isinstance(result, Exception) else None,
                                                         return_value=None if isinstance(result, Exception) else result))
    return adapter


@pytest.mark.asyncio
async def test_the_adapter_reacts_and_the_turn_is_marked_answered(monkeypatch):
    adapter, event = _adapter(True), _event()
    assert await react_to_silent_turn(adapter, event, event.source, {"final_response": "[SILENT] 👍"}) is True
    adapter.react_to_message.assert_awaited_once_with(event, "👍")
    assert event._answered_with_reaction is True


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", [False, RuntimeError("boom")], ids=["refused", "raised"])
async def test_a_reaction_that_cannot_be_sent_leaves_the_turn_silent(outcome):
    adapter, event = _adapter(outcome), _event()
    assert await react_to_silent_turn(adapter, event, event.source, {"final_response": "[SILENT] 👍"}) is False
    assert getattr(event, "_answered_with_reaction", False) is False


@pytest.mark.asyncio
async def test_a_platform_with_no_adapter_to_react_through_stays_silent():
    event = _event()
    assert await react_to_silent_turn(None, event, event.source, {"final_response": "[SILENT] 👍"}) is False


@pytest.mark.asyncio
@pytest.mark.parametrize("final,extra", [
    ("[SILENT]", {}), ("Here you go", {}), ("[SILENT] 👍", {"queued_terminal_inbound_id": "m-9"}),
])
async def test_no_reaction_unless_this_turn_chose_one(final, extra):
    adapter, event = _adapter(True), _event()
    assert await react_to_silent_turn(adapter, event, event.source, {"final_response": final, **extra}) is False
    adapter.react_to_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_a_peer_bot_and_a_machinery_event_are_never_reacted_to():
    adapter = _adapter(True)
    peer = _event(_source(is_bot=True))
    assert await react_to_silent_turn(adapter, peer, peer.source, {"final_response": "[SILENT] 👍"}) is False
    internal = _event(internal=True)
    assert await react_to_silent_turn(adapter, internal, internal.source, {"final_response": "[SILENT] 👍"}) is False
    adapter.react_to_message.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("stored,expected", [
    ({"success": True, "reactions": []}, True), ({"error": "No user message to react to yet."}, False),
])
async def test_a_local_conversation_reacts_through_the_persisted_agent_reaction(monkeypatch, stored, expected):
    sent = []

    def react(emoji, message_row_id=None, messages_back=None):
        sent.append(emoji)
        return json.dumps(stored)

    monkeypatch.setattr("tools.react_to_message_tool.react_to_message_tool", react)
    source = _source(platform=Platform.LOCAL)
    event = _event(source)
    assert await react_to_silent_turn(None, event, source, {"final_response": "NO_REPLY 🙌"}) is expected
    assert sent == ["🙌"]


def test_a_direct_message_keeps_a_chosen_reaction_silent_but_not_a_bare_marker(monkeypatch, tmp_path):
    runner = _runner(monkeypatch, tmp_path)
    source = _source()
    healthy = {"completed": True}
    assert runner._silence_allowed_for_source(source, None, True, {**healthy, "final_response": "[SILENT] 👍"}) is True
    assert runner._silence_allowed_for_source(source, None, True, {**healthy, "final_response": "[SILENT]"}) is False
    assert runner._silence_allowed_for_source(source, None, True, {**healthy, "final_response": "ok 👍"}) is False
    failed = {"failed": True, "final_response": "[SILENT] 👍"}
    assert runner._silence_allowed_for_source(source, None, True, failed) is False


@pytest.fixture
def _reactions_on(monkeypatch):
    monkeypatch.setenv("TELEGRAM_REACTIONS", "true")


def _telegram():
    from plugins.platforms.telegram.adapter import TelegramAdapter

    adapter = object.__new__(TelegramAdapter)
    adapter.platform = Platform.TELEGRAM
    adapter.config = PlatformConfig(enabled=True, token="fake-token")
    adapter._bot = AsyncMock()
    adapter._bot.set_message_reaction = AsyncMock()
    return adapter


@pytest.mark.asyncio
async def test_telegram_reacts_on_the_users_message_and_the_success_swap_does_not_replace_it(_reactions_on):
    adapter, event = _telegram(), _event()
    assert await adapter.react_to_message(event, "👍") is True
    adapter._bot.set_message_reaction.assert_awaited_once()
    assert adapter._bot.set_message_reaction.await_args.kwargs["reaction"] == "👍"
    adapter._bot.set_message_reaction.reset_mock()
    event._answered_with_reaction = True
    await adapter.on_processing_complete(event, ProcessingOutcome.SUCCESS)
    adapter._bot.set_message_reaction.assert_not_awaited()


@pytest.mark.asyncio
async def test_telegram_with_reactions_off_or_a_failing_api_sends_nothing(monkeypatch):
    monkeypatch.delenv("TELEGRAM_REACTIONS", raising=False)
    off = _telegram()
    off.config.extra["reactions"] = False
    assert await off.react_to_message(_event(), "👍") is False
    off._bot.set_message_reaction.assert_not_awaited()
    monkeypatch.setenv("TELEGRAM_REACTIONS", "true")
    failing = _telegram()
    failing._bot.set_message_reaction.side_effect = RuntimeError("REACTION_INVALID")
    assert await failing.react_to_message(_event(), "👍") is False

