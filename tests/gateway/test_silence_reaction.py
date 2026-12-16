from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from gateway.config import Platform, PlatformConfig
from gateway.platforms.event import MessageEvent, MessageType, ProcessingOutcome
from gateway.response_filters import (
    SilenceMarkerStreamHold,
    is_intentional_silence_response,
    is_partial_silence_marker,
    strip_silence_marker_lines,
)
from gateway.session import SessionSource
from gateway.silent_reaction import react_to_silent_turn, record_accepted_reaction, take_accepted_reaction
from tests.gateway.test_gateway_silence_tokens import _runner


@pytest.mark.parametrize("text", ["[SILENT] 👍", "NO_REPLY ❤️", "[SILENT]\n🙏", "[SILENT] 👍🏽"])
def test_a_marker_with_an_emoji_is_still_silence_and_never_a_reaction(text):
    assert is_intentional_silence_response(text)


def test_the_tool_records_one_accepted_reaction_per_turn():
    record_accepted_reaction("k", "👍")
    record_accepted_reaction("k", "❤️")
    assert take_accepted_reaction("k") == "❤️"
    assert take_accepted_reaction("k") is None
    record_accepted_reaction("k", "👍")
    record_accepted_reaction("k", "")
    assert take_accepted_reaction("k") is None


def test_a_reaction_after_a_real_reply_is_dropped_with_the_marker():
    assert strip_silence_marker_lines("Done, it is booked.\n\n[SILENT] 👍") == "Done, it is booked."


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
    assert await react_to_silent_turn(adapter, event, event.source, {"final_response": "", "reaction": "👍"}) is True
    adapter.react_to_message.assert_awaited_once_with(event, "👍")
    assert event._answered_with_reaction is True


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", [False, RuntimeError("boom")], ids=["refused", "raised"])
async def test_a_reaction_that_cannot_be_sent_leaves_the_turn_silent(outcome):
    adapter, event = _adapter(outcome), _event()
    assert await react_to_silent_turn(adapter, event, event.source, {"final_response": "", "reaction": "👍"}) is False
    assert getattr(event, "_answered_with_reaction", False) is False


@pytest.mark.asyncio
async def test_a_platform_with_no_adapter_to_react_through_stays_silent():
    event = _event()
    assert await react_to_silent_turn(None, event, event.source, {"final_response": "", "reaction": "👍"}) is False


@pytest.mark.asyncio
@pytest.mark.parametrize("final,extra", [
    ("[SILENT]", {}), ("Here you go", {}), ("[SILENT] 👍", {}),
    ("", {"reaction": "👍", "queued_terminal_inbound_id": "m-9"}),
])
async def test_no_reaction_unless_this_turn_chose_one(final, extra):
    adapter, event = _adapter(True), _event()
    assert await react_to_silent_turn(adapter, event, event.source, {"final_response": final, **extra}) is False
    adapter.react_to_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_a_peer_bot_and_a_machinery_event_are_never_reacted_to():
    adapter = _adapter(True)
    peer = _event(_source(is_bot=True))
    assert await react_to_silent_turn(adapter, peer, peer.source, {"final_response": "", "reaction": "👍"}) is False
    internal = _event(internal=True)
    assert await react_to_silent_turn(adapter, internal, internal.source, {"final_response": "", "reaction": "👍"}) is False
    adapter.react_to_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_a_local_conversation_keeps_the_reaction_the_tool_already_stored():
    source = _source(platform=Platform.LOCAL)
    event = _event(source)
    assert await react_to_silent_turn(None, event, source, {"final_response": "", "reaction": "🙌"}) is True
    assert event._answered_with_reaction is True
