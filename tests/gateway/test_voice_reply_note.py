"""A spoken turn tells the model its reply will be read aloud, per turn, never in the system prompt.

The surface marks the executing agent's spoken-reply flag and the note rides the user message
(``agent/voice_turn_route.py::voice_turn_note``), so the cached prefix is untouched and a typed turn in
the same session gets nothing.
"""
from types import SimpleNamespace

from agent.voice_turn_route import VOICE_TURN_NOTE, voice_turn_note
from gateway.session_surface import arm_surface_turn, surface_note, surface_turn_scope
from speech.synthesis.streaming import SPEECH_INTERRUPTED_NOTE
from tui_gateway import server


def _spoken_note_of_turn(committed):
    agent = SimpleNamespace(valid_tool_names=set())
    with surface_turn_scope(committed):
        arm_surface_turn(agent)
    return voice_turn_note(agent)


def test_spoken_turn_carries_the_voice_reply_note():
    assert _spoken_note_of_turn({"voice_turn": True}) == VOICE_TURN_NOTE
    assert surface_note({"voice_turn": True}) == ""


def test_typed_turn_carries_nothing():
    assert surface_note({}) == ""
    assert surface_note({"voice_turn": False}) == ""
    assert _spoken_note_of_turn({}) == ""
    assert _spoken_note_of_turn({"voice_turn": False}) == ""


def test_note_forbids_the_things_that_cannot_be_spoken():
    lowered = VOICE_TURN_NOTE.lower()
    for word in ("markdown", "lists", "urls"):
        assert word in lowered
    assert "short" in lowered


def test_barge_in_note_rides_the_surface_and_the_voice_note_rides_the_reply_marker():
    committed = {"voice_turn": True, "interrupted": True}

    assert surface_note(committed) == SPEECH_INTERRUPTED_NOTE
    assert _spoken_note_of_turn(committed) == VOICE_TURN_NOTE


def test_voice_live_delegation_is_not_a_chained_voice_turn():
    committed = {"surface": "voice-live", "voice_context": "hi"}

    assert VOICE_TURN_NOTE not in surface_note(committed)
    assert _spoken_note_of_turn(committed) == ""


def test_executing_admission_marks_the_turn_as_spoken():
    agent = SimpleNamespace(valid_tool_names=set())

    with surface_turn_scope({"voice_turn": True}):
        arm_surface_turn(agent)
        assert agent._spoken_reply_pending is True
    arm_surface_turn(agent)
    assert agent._spoken_reply_pending is False


def test_tui_gateway_surface_note_never_carries_the_voice_note():
    session = {"agent": SimpleNamespace(valid_tool_names=set()), "client_surface": ""}

    assert server._hud_surface_note(session) == ""
