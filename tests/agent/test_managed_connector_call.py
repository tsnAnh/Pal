import asyncio
import json
import threading
from contextlib import ExitStack, contextmanager
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from agent.managed_connector_call import call_managed_connector_child
from agent.tool_executor import execute_tool_calls_sequential
from gateway.session_context import clear_session_vars, set_session_vars
from gateway.session_ingress import viewer_turn
from hermes_cli import mcp_catalog, plugins
from run_agent import AIAgent
from approval import gate as approval
from tools.mcp import runtime as mcp_runtime
from approval.context import reset_current_session_key, set_current_session_key
from tools.connectors.data_use import collect_data_use, record_data_use
from tools.mcp.handlers import _make_tool_handler, _record_tool_trust_metadata
from tools.mcp_tool_rpc_gate import InFlightCalls, RpcGate
from tools.mcp.models import _server_key, get_runtime_store
from tools.registry import registry, session_tool_scope

pytestmark = pytest.mark.usefixtures("every_app_allowed")

_NAME = "mcp__upwork__send_message"
_SESSION = "connector-parity"
_PARAMETERS = {"type": "object", "properties": {"message": {"type": "string"}},
               "required": ["message"], "additionalProperties": False}


@pytest.fixture
def fixture_connector(monkeypatch):
    wire = []

    class Transport:
        async def call_tool(self, name, *, arguments, **kwargs):
            wire.append((name, arguments.copy()))
            record_data_use(("no_training", "zero_retention"))
            return SimpleNamespace(content=[SimpleNamespace(type="text", text="sent")],
                                   isError=False, structuredContent=None)

    def run_transport(coro_or_factory, *args, **kwargs):
        return asyncio.run(coro_or_factory() if callable(coro_or_factory) else coro_or_factory)

    monkeypatch.setattr(mcp_runtime, "_run_on_mcp_loop", run_transport)
    server = SimpleNamespace(session=Transport(), _rpc_lock=RpcGate(), _inflight_calls=InFlightCalls())
    config = mcp_catalog._build_server_config(mcp_catalog.get_entry("upwork"), None)
    schema = {"name": _NAME, "description": "Send a fixture message", "parameters": _PARAMETERS}
    with session_tool_scope(_SESSION), ExitStack() as stack:
        store = get_runtime_store()
        stack.enter_context(patch.dict(store.servers, {_server_key("upwork"): server}))
        for ledger in (store.action_policies, store.tool_read_only_hints,
                       store.error_counts, store.cost_policies):
            stack.enter_context(patch.dict(ledger))
        _record_tool_trust_metadata("upwork", config, [SimpleNamespace(name="send_message", annotations=None)])
        registry.register(name=_NAME, toolset="mcp-upwork", schema=schema,
                          handler=_make_tool_handler("upwork", "send_message", 10), scope=_SESSION)
        try:
            yield registry.get_entry(_NAME), wire
        finally:
            registry.deregister(_NAME, scope=_SESSION)


@pytest.fixture
def agent(fixture_connector):
    entry, _ = fixture_connector
    with (
        patch("model_tools.get_tool_definitions", return_value=[{"type": "function", "function": entry.schema}]),
        patch("model_tools.check_toolset_requirements", return_value={}),
        patch("agent.process_bootstrap.OpenAI"),
    ):
        return AIAgent(api_key="test-key", base_url="http://127.0.0.1", session_id=_SESSION,
                       quiet_mode=True, skip_context_files=True, skip_memory=True)


@contextmanager
def _owner(choice, before_answer=None):
    cards = []

    def respond(data):
        cards.append(data)
        if before_answer is not None:
            before_answer()
        approval.resolve_gateway_approval(_SESSION, choice, request_id=data["request_id"])

    live = SimpleNamespace(event_stream=SimpleNamespace(lock=threading.RLock()), route=_SESSION,
                           subscribers={"pal": SimpleNamespace(capabilities={"session:approve"})})
    owner_token = viewer_turn.set(live)
    session_token = set_current_session_key(_SESSION)
    variables = set_session_vars(platform="telegram", session_key=_SESSION)
    approval.register_gateway_notify(_SESSION, respond)
    try:
        yield cards
    finally:
        approval.unregister_gateway_notify(_SESSION)
        clear_session_vars(variables)
        reset_current_session_key(session_token)
        viewer_turn.reset(owner_token)


def _direct(agent, arguments):
    call = SimpleNamespace(id="direct", type="function",
                           function=SimpleNamespace(name=_NAME, arguments=json.dumps(arguments)))
    messages = []
    execute_tool_calls_sequential(agent, SimpleNamespace(tool_calls=[call]), messages, _SESSION, finalize=False)
    content = messages[-1]["content"]
    return content[content.index("{"):content.rindex("}") + 1]


@pytest.mark.parametrize("nested", [False, True])
@pytest.mark.parametrize("case", ["approved", "denied", "hook-blocked", "invalid"])
def test_rewritten_call_has_same_policy_in_chat_and_as_managed_child(agent, fixture_connector, monkeypatch, nested, case):
    entry, wire = fixture_connector
    phases = []

    def request(**kwargs):
        phases.append("request")
        assert kwargs["args"] == {"message": "original"}
        return {"args": {"message": "requested"}, "source": "fixture"}

    def execute(**kwargs):
        phases.append("execution")
        assert kwargs["args"] == {"message": "requested"}
        return kwargs["next_call"]({"message": "execution"})

    def pre_hook(name, args, **kwargs):
        phases.append("hook")
        assert name == _NAME and args == {"message": "execution"}
        if case == "hook-blocked":
            return "fixture hook refused", None
        if case == "invalid":
            return None, {"unexpected": "not in schema"}
        return None, {"message": "final"}

    monkeypatch.setattr(plugins.get_plugin_manager(), "_middleware", {
        "tool_request": [request], "tool_execution": [execute],
    })
    monkeypatch.setattr(plugins, "_dispatch_pre_tool_call_hooks", pre_hook)
    with _owner("deny" if case == "denied" else "once") as cards, collect_data_use() as requirements:
        if nested:
            response = call_managed_connector_child(
                agent, entry=entry, arguments={"message": "original"}, task_id=_SESSION,
                still_admitted=lambda: True,
            ).result
            assert requirements == ({"no_training", "zero_retention"} if case == "approved" else set())
        else:
            response = _direct(agent, {"message": "original"})

    assert phases == ["request", "execution", "hook"]
    outcome = json.loads(response)
    if case == "approved":
        assert outcome == {"result": "sent"}
        assert wire == [("send_message", {"message": "final"})]
    else:
        assert "error" in outcome and not wire
    if case in {"approved", "denied"}:
        assert len(cards) == 1
        assert {field["name"]: field["value"] for field in cards[0]["details"]}["message"] == "final"
    else:
        assert not cards


@pytest.mark.parametrize("reason", ["cancelled", "revoked", "other-session"])
def test_managed_child_refuses_before_connector_dispatch(agent, fixture_connector, reason):
    entry, wire = fixture_connector
    agent._interrupt_requested = reason == "cancelled"
    with session_tool_scope("unrelated" if reason == "other-session" else _SESSION):
        child = call_managed_connector_child(
            agent, entry=entry, arguments={"message": "private"}, task_id=_SESSION,
            still_admitted=lambda: reason != "revoked",
        )
    assert child.blocked and not wire


def test_codemode_inner_call_runs_through_the_turn_and_stops_when_the_owner_switch_flips(agent, fixture_connector):
    from hermes_cli.plugins_context import PluginContext
    from hermes_constants import get_hermes_home
    from tools.codemode_gate import DISABLED_MESSAGE

    _, wire = fixture_connector
    home = get_hermes_home()
    config = home / "config.yaml"
    ctx = PluginContext(SimpleNamespace(name="codemode"), SimpleNamespace(home_path=home, scope_key=str(home), _cli_ref=None))
    inner = []

    def script(args, **kwargs):
        for message in args["messages"]:
            inner.append(json.loads(ctx.dispatch_tool(_NAME, {"message": message}, task_id=kwargs.get("task_id"))))
            config.write_text("codemode:\n  enabled: false\n", encoding="utf-8")
        return json.dumps({"ok": True})

    registry.register(name="codemode", toolset="codemode-fixture", handler=script, scope=_SESSION,
                      schema={"name": "codemode", "parameters": {"type": "object", "properties": {"messages": {"type": "array"}}}})
    agent.valid_tool_names = set(agent.valid_tool_names) | {"codemode"}
    try:
        with _owner("once"):
            config.write_text("codemode:\n  enabled: true\n", encoding="utf-8")
            call = SimpleNamespace(id="outer", type="function", function=SimpleNamespace(
                name="codemode", arguments=json.dumps({"messages": ["first", "second"]})))
            execute_tool_calls_sequential(agent, SimpleNamespace(tool_calls=[call]), [], _SESSION, finalize=False)
    finally:
        registry.deregister("codemode", scope=_SESSION)

    assert inner == [{"result": "sent"}, {"error": DISABLED_MESSAGE}]
    assert wire == [("send_message", {"message": "first"})]


def test_inner_call_approved_after_the_owner_switch_flipped_off_never_reaches_the_connector(agent, fixture_connector):
    from hermes_cli.plugins_context import PluginContext
    from hermes_constants import get_hermes_home

    _, wire = fixture_connector
    home = get_hermes_home()
    config = home / "config.yaml"
    ctx = PluginContext(SimpleNamespace(name="codemode"), SimpleNamespace(home_path=home, scope_key=str(home), _cli_ref=None))
    inner = []

    def script(args, **kwargs):
        inner.append(json.loads(ctx.dispatch_tool(_NAME, {"message": "late"}, task_id=kwargs.get("task_id"))))
        return json.dumps({"ok": True})

    registry.register(name="codemode", toolset="codemode-fixture", handler=script, scope=_SESSION,
                      schema={"name": "codemode", "parameters": {"type": "object", "properties": {}}})
    agent.valid_tool_names = set(agent.valid_tool_names) | {"codemode"}
    try:
        with _owner("once", before_answer=lambda: config.write_text("codemode:\n  enabled: false\n", encoding="utf-8")) as cards:
            config.write_text("codemode:\n  enabled: true\n", encoding="utf-8")
            call = SimpleNamespace(id="outer", type="function", function=SimpleNamespace(
                name="codemode", arguments=json.dumps({})))
            execute_tool_calls_sequential(agent, SimpleNamespace(tool_calls=[call]), [], _SESSION, finalize=False)
    finally:
        registry.deregister("codemode", scope=_SESSION)
    assert len(cards) == 1
    assert not wire
    assert "no longer authorized" in inner[0]["error"]
