"""``ctx.dispatch_tool`` for connector tools. Failure cases covered: a connector call with no running
turn falling back to the unmanaged registry; the Codemode plugin reaching a connector while the owner
switch is off; the switch flipping off mid-script and the next inner call still running; another
plugin being gated by the Codemode switch; non-connector tools changing behaviour."""

from __future__ import annotations

import json
from types import SimpleNamespace

import hermes_yaml as yaml
import pytest

from agent.managed_connector_call import ConnectorChildResult
from agent.running_tool_turn import bound_running_tool_turn
from hermes_cli.plugins_context import PluginContext
from tools.codemode_gate import DISABLED_MESSAGE, NO_TURN_MESSAGE
from tools.registry import registry

class _Agent:
    pass


_CONNECTOR = "mcp__fixture__ping"
_PLAIN = "fixture_plain"


def _switch(owner, enabled: bool) -> None:
    (owner / "config.yaml").write_text(yaml.safe_dump({"codemode": {"enabled": enabled}}), encoding="utf-8")


@pytest.fixture
def world(tmp_path, monkeypatch):
    owner = tmp_path / "root"
    bot = owner / "profiles" / "bot"
    bot.mkdir(parents=True)
    _switch(owner, True)
    unmanaged = []
    schema = {"parameters": {"type": "object", "properties": {}}}
    registry.register(name=_CONNECTOR, toolset="mcp-fixture", schema={"name": _CONNECTOR, **schema},
                      handler=lambda args, **kw: unmanaged.append(args) or json.dumps({"unmanaged": True}))
    registry.register(name=_PLAIN, toolset="fixture", schema={"name": _PLAIN, **schema},
                      handler=lambda args, **kw: json.dumps({"plain": True}))
    managed = []

    def fake_child(agent, *, entry, arguments, task_id, still_admitted):
        managed.append({"agent": agent, "task_id": task_id, "still_admitted": still_admitted})
        return ConnectorChildResult("child", json.dumps({"managed": True}) if still_admitted() else "refused", False)

    monkeypatch.setattr("agent.managed_connector_call.call_managed_connector_child", fake_child)
    manager = SimpleNamespace(home_path=bot, scope_key=str(bot), _cli_ref=None)
    try:
        yield SimpleNamespace(owner=owner, manager=manager, managed=managed, unmanaged=unmanaged)
    finally:
        registry.deregister(_CONNECTOR)
        registry.deregister(_PLAIN)


def _ctx(world, plugin: str = "codemode") -> PluginContext:
    return PluginContext(SimpleNamespace(name=plugin), world.manager)


def test_connector_call_without_a_running_turn_is_refused_not_dispatched(world):
    result = json.loads(_ctx(world).dispatch_tool(_CONNECTOR, {}))

    assert result == {"error": NO_TURN_MESSAGE}
    assert world.managed == [] and world.unmanaged == []


def test_connector_call_runs_on_the_running_turn(world):
    agent = _Agent()
    with bound_running_tool_turn(agent, "task-1"):
        result = json.loads(_ctx(world).dispatch_tool(_CONNECTOR, {"a": 1}, task_id="task-9"))

    assert result == {"managed": True}
    assert world.managed[0]["agent"] is agent and world.managed[0]["task_id"] == "task-9"
    assert world.unmanaged == []


def test_codemode_is_refused_while_the_owner_switch_is_off(world):
    _switch(world.owner, False)
    with bound_running_tool_turn(_Agent(), "task-1"):
        result = json.loads(_ctx(world).dispatch_tool(_CONNECTOR, {}))

    assert result == {"error": DISABLED_MESSAGE}
    assert world.managed == [] and world.unmanaged == []


def test_flipping_the_switch_off_mid_script_refuses_the_next_inner_call(world):
    ctx = _ctx(world)
    with bound_running_tool_turn(_Agent(), "task-1"):
        assert json.loads(ctx.dispatch_tool(_CONNECTOR, {})) == {"managed": True}
        _switch(world.owner, False)
        assert json.loads(ctx.dispatch_tool(_CONNECTOR, {})) == {"error": DISABLED_MESSAGE}

    assert len(world.managed) == 1
    assert world.managed[0]["still_admitted"]() is False


def test_other_plugins_are_not_gated_by_the_codemode_switch_but_stay_managed(world):
    _switch(world.owner, False)
    with bound_running_tool_turn(_Agent(), "task-1"):
        result = json.loads(_ctx(world, "other-plugin").dispatch_tool(_CONNECTOR, {}))

    assert result == {"managed": True} and world.unmanaged == []
    assert _ctx(world, "other-plugin").dispatch_tool(_CONNECTOR, {}) == json.dumps({"error": NO_TURN_MESSAGE})


def test_non_connector_tools_keep_the_plain_registry_path(world):
    _switch(world.owner, False)

    assert json.loads(_ctx(world).dispatch_tool(_PLAIN, {})) == {"plain": True}
    assert world.managed == []
