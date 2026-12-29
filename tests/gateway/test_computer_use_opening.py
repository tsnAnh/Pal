"""A fresh interactive CLI admission can request exactly one normal tool round."""

import json
from types import SimpleNamespace

import pytest

from gateway.session_cli_turn import admit_cli_turn, cli_turn_scope, computer_prelude
from gateway.session_finite import finite_turn_scope
from gateway.session_policy import LocalSessionPolicy
from persistence.core.errors import AuthorityRefusal


def test_observation_is_explicit_and_bound_to_the_interactive_admission():
    fields = admit_cli_turn({"observe_computer": True})["cli_turn_v1"]
    from tools.computer_use.schema import COMPUTER_USE_SCHEMA, program_schema

    schema = {**COMPUTER_USE_SCHEMA, **program_schema()}
    if "code" not in schema["parameters"]["properties"]:
        pytest.skip("requires quickjs-ng")
    tools = [{"type": "function", "function": schema}]

    def opening(toolsets=("computer_use",), source="cli", history=(), message="admission", catalog=tools):
        request = json.dumps({"toolsets": toolsets} if toolsets else {})
        policy = LocalSessionPolicy(source, "cli", ".", None, ("computer_use",), "{}", request, "{}")
        return list(computer_prelude(message, policy, catalog, history) or ())

    assert not opening()
    assert not admit_cli_turn({"observe_computer": True, "finite": True})
    with cli_turn_scope("admission", fields), finite_turn_scope(False):
        assert opening() == [("", "computer_use", {"action": "program", "code": "shot()", "capture_after": True})]
        assert not opening(toolsets=None)
        assert not opening(toolsets=("computer_use", "file"))
        assert not opening(source="oneshot")
        assert not opening(history=[{"role": "user", "content": "old task"}])
        assert not opening(message="another")
        assert not opening(catalog=[])
        props = {**schema["parameters"]["properties"], "device": {"type": "string"}}
        assert not opening(catalog=[{"function": {**schema, "parameters": {"properties": props}}}])
        assert not opening(catalog=[{"function": COMPUTER_USE_SCHEMA}])
        with finite_turn_scope(True):
            assert not opening()
    with pytest.raises(AuthorityRefusal):
        admit_cli_turn({"observe_computer": "no"})

def test_the_turn_runner_opens_only_an_owned_fresh_chat_and_a_new_bots_introduction_goes_first(monkeypatch):
    """TurnRunner's wiring: an approval-owned fresh admission gets the observation; a turn with no
    approval owner never does; a new bot's scripted introduction takes precedence."""
    from agent import bot_opening
    from gateway.run_turn_runner import TurnRunner
    from gateway.session_policy import _ACTIVE_POLICY
    from tests.gateway.test_agent_cache import _make_runner
    from tools.computer_use.schema import COMPUTER_USE_SCHEMA, program_schema

    schema = {**COMPUTER_USE_SCHEMA, **program_schema()}
    if "code" not in schema["parameters"]["properties"]:
        pytest.skip("requires quickjs-ng")
    introduction = [("", "clarify", {"question": "What should I do for you?"})]
    tools = [{"type": "function", "function": schema}]

    def opening(owned=True, new_bot=False):
        ctx = SimpleNamespace(session_id="s1", source=None, inbound_message_id="admission",
                              persist_user_display_kind=None)
        turn = TurnRunner(_make_runner(), ctx)
        turn._approval_owner = (SimpleNamespace(sessions={}), "s1", 1) if owned else None
        monkeypatch.setattr(bot_opening, "bot_opening_prelude",
                            lambda *_a, **_kw: iter(introduction) if new_bot else None)
        agent = SimpleNamespace(tools=tools)
        return [step[1:] for step in turn._opening_prelude(agent, []) or ()]

    request = json.dumps({"toolsets": ["computer_use"]})
    token = _ACTIVE_POLICY.set(LocalSessionPolicy("cli", "cli", ".", None, ("computer_use",), "{}", request, "{}"))
    try:
        with cli_turn_scope("admission", admit_cli_turn({"observe_computer": True})["cli_turn_v1"]), \
                finite_turn_scope(False):
            assert opening() == [("computer_use", {"action": "program", "code": "shot()", "capture_after": True})]
            assert opening(owned=False) == []
            assert opening(new_bot=True) == [step[1:] for step in introduction]
            assert opening(owned=False, new_bot=True) == []
    finally:
        _ACTIVE_POLICY.reset(token)
