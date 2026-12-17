"""A spoken turn tells the model its reply will be read aloud, per turn, never in the system prompt.

The surface marks the turn (``agent._spoken_reply_pending``); the note rides the model-bound message
through ``agent.voice_turn_route.voice_turn_note``, never the surface note, so the cached prefix is
untouched and a typed turn in the same session gets nothing.
"""
from types import SimpleNamespace

from agent.voice_turn_route import VOICE_TURN_NOTE, voice_turn_note
from gateway.session_surface import arm_surface_turn, surface_note, surface_turn_note, surface_turn_scope
from speech.synthesis.streaming import SPEECH_INTERRUPTED_NOTE


def _armed(committed):
    agent = SimpleNamespace(valid_tool_names=set())
    with surface_turn_scope(committed):
        arm_surface_turn(agent)
    return agent


def test_spoken_turn_carries_the_voice_reply_note():
    assert VOICE_TURN_NOTE in voice_turn_note(_armed({"voice_turn": True}))


def test_typed_turn_carries_nothing():
    assert surface_note({}) == ""
    assert surface_note({"voice_turn": False}) == ""
    assert voice_turn_note(_armed({})) == ""
    assert voice_turn_note(_armed({"voice_turn": False})) == ""


def test_the_surface_note_never_carries_the_spoken_reply_note():
    assert surface_note({"voice_turn": True}) == ""


def test_note_forbids_the_things_that_cannot_be_spoken():
    lowered = VOICE_TURN_NOTE.lower()
    for word in ("markdown", "lists", "urls"):
        assert word in lowered
    assert "short" in lowered


def test_barge_in_note_rides_the_surface_and_the_voice_note_rides_the_turn():
    committed = {"voice_turn": True, "interrupted": True}
    agent = _armed(committed)

    assert surface_note(committed) == SPEECH_INTERRUPTED_NOTE
    assert VOICE_TURN_NOTE in voice_turn_note(agent)


def test_voice_live_delegation_is_not_a_chained_voice_turn():
    committed = {"surface": "voice-live", "voice_context": "hi"}

    assert VOICE_TURN_NOTE not in surface_note(committed)
    assert voice_turn_note(_armed(committed)) == ""


def test_executing_admission_marks_the_turn_spoken_and_a_later_typed_turn_unmarked():
    agent = SimpleNamespace(valid_tool_names=set())

    with surface_turn_scope({"voice_turn": True}):
        assert surface_turn_note(agent) == ""
        arm_surface_turn(agent)
        assert agent._spoken_reply_pending is True
        assert agent._voice_turn_pending is True
    arm_surface_turn(agent)
    assert agent._spoken_reply_pending is False
    assert agent._voice_turn_pending is False
