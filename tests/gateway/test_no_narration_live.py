"""An app's turn reaches the viewer as its final reply only: text a model writes beside its tool calls is
not shown, not in history and not in the next request, whatever ``display.interim_assistant_messages`` says.

Real ``GatewayRunner._run_agent`` on a ``LOCAL`` source, a recording session authority (the viewers'
event stream), a real ``AIAgent`` and a loopback model.
"""

import os
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from gateway.config import Platform, StreamingConfig
from gateway.session import SessionSource
from gateway.session_controls import visible_projection
from gateway.session_local import LocalSessionAdapter
from gateway.session_results import execution_result
from gateway.session_settlement_recovery import completion_payload
from gateway.session_timeline_entries import timeline_entries
from tests.fakes.fake_llm_provider import DropMidStream, FakeLLMServer, Text, ToolCall, write_hermes_home
from tests.gateway.test_run_progress_topics import ProgressCaptureAdapter, _make_runner

OPENING = "I will check the todo list first."
SECOND = "Now looking once more at it."
THIRD = "One last look before answering."
FINAL = "Everything on the list is done."

_CONFIG = (
    "updates:\n  check: false\n"
    "models_dev:\n  url: http://127.0.0.1:9/api.json\n"
    "skills:\n  creation_nudge_interval: 0\nmemory:\n  nudge_interval: 0\n"
    'tools:\n  tool_search:\n    enabled: "off"\n'
    "display:\n  interim_assistant_messages: {policy}\n"
)


def _narrated_turn():
    return [ToolCall("todo_list", {}, text=OPENING), ToolCall("todo_list", {}, text=SECOND),
            ToolCall("todo_list", {}, text=THIRD), Text(FINAL)]


async def _local_turn(monkeypatch, script, *, policy="true", surface="desktop", **turn_kwargs):
    import gateway.run as gateway_run

    from tools import toolsets

    tools_for = toolsets._get_platform_tools
    monkeypatch.setattr(toolsets, "_get_platform_tools", lambda config, _, *args, **kw: tools_for(config, "cli", *args, **kw))
    monkeypatch.setattr(gateway_run, "_platform_config_key", lambda platform: surface)
    home = Path(os.environ["HERMES_HOME"])
    authority = MagicMock()
    authority.sessions = {"sid": MagicMock()}
    authority.persistence.aio.admissions.list = AsyncMock(return_value=[])
    authority.db.get_session.return_value = {"runtime_generation": 1}
    authority.publish_execution.return_value = True
    source = SessionSource(platform=Platform.LOCAL, chat_id="sid", user_id="u", chat_type="dm")
    with FakeLLMServer(script) as srv:
        write_hermes_home(home, srv.base_url, extra_config=_CONFIG.format(policy=policy))
        monkeypatch.setattr(gateway_run, "_hermes_home", home)
        monkeypatch.setattr(gateway_run, "_resolve_runtime_agent_kwargs", lambda: {
            "api_key": "sk-fake-e2e", "base_url": srv.base_url, "provider": "custom",
            "api_mode": "chat_completions"})
        local = LocalSessionAdapter(authority)
        runner = _make_runner(local)
        runner.session_authority = authority
        runner.config.streaming = StreamingConfig(enabled=True, edit_interval=0.01, buffer_threshold=1, cursor="")
        captured = {}
        token = execution_result.set(captured)
        try:
            result = await runner._run_agent(
                message="check my todos", context_prompt="", history=[], source=source,
                session_id="sid", session_key="agent:main:local:sid", **turn_kwargs)
        finally:
            execution_result.reset(token)
        requests = [body["messages"] for body in srv.main_requests()]
    reply = None if result.get("already_sent") else result["final_response"]
    complete = completion_payload({"admission_id": "a1", "request_id": "r1"}, {"outcome": "completed"},
                                  reply, captured)
    frames = [(c.args[2], c.args[3]) for c in authority.publish_execution.call_args_list]
    return frames, complete, result, requests


def _texts(frames, kind):
    return [payload["text"] for name, payload in frames if name == kind and payload.get("text")]


def _history_replies(result):
    rows = visible_projection(result["messages"], os.environ["HERMES_HOME"])
    return [row["text"].strip() for row in rows if row["role"] == "assistant" and (row.get("text") or "").strip()]


def _timeline_replies(result):
    """The bubbles ``session.timeline`` (what the Pal app loads) paints for the stored turn."""
    rows = [{**row, "_row_id": n} for n, row in enumerate(result["messages"], 1) if row["role"] != "system"]
    entries = timeline_entries(rows, {row["_row_id"] for row in rows}, os.environ["HERMES_HOME"])
    return [entry["text"].strip() for entry in entries if entry["role"] == "assistant" and entry["text"].strip()]


def _holds(rows, *lines):
    return [line for line in lines if line in str(rows)]


@pytest.mark.asyncio
@pytest.mark.parametrize("surface", ["desktop", "ios"])
@pytest.mark.parametrize("policy", ["first", "true", "false"])
async def test_an_owner_turn_is_one_message_live_and_after_reload(monkeypatch, policy, surface):
    frames, complete, result, requests = await _local_turn(monkeypatch, _narrated_turn(), policy=policy, surface=surface)

    assert _texts(frames, "message.interim") == []
    assert "".join(_texts(frames, "message.delta")) == FINAL
    assert complete["text"] == FINAL
    assert _history_replies(result) == [FINAL]
    assert _timeline_replies(result) == [FINAL]
    assert _holds(requests, OPENING, SECOND, THIRD) == []
    assert _holds(result["messages"], OPENING, SECOND, THIRD) == []


@pytest.mark.asyncio
async def test_a_wake_turn_is_its_final_only(monkeypatch):
    frames, complete, result, requests = await _local_turn(
        monkeypatch, [ToolCall("todo_list", {}, text=OPENING), Text(FINAL)],
        persist_user_display_kind="process_complete")

    assert _texts(frames, "message.interim") == []
    assert complete["text"] == FINAL
    assert _history_replies(result) == [FINAL]
    assert _holds(requests, OPENING) == []


@pytest.mark.asyncio
async def test_the_terminal_still_shows_the_lines_between_tools_and_streams_the_reply(monkeypatch):
    frames, complete, _, requests = await _local_turn(monkeypatch, _narrated_turn(), surface="cli")

    deltas = _texts(frames, "message.delta")
    assert len(deltas) > 6 and "".join(deltas).endswith(FINAL)
    assert complete["text"] == FINAL
    assert _holds(requests, OPENING, SECOND, THIRD) == [OPENING, SECOND, THIRD]


@pytest.mark.asyncio
async def test_a_reply_cut_off_mid_stream_arrives_once_and_whole_with_no_partial_bubble(monkeypatch):
    frames, complete, _, _ = await _local_turn(
        monkeypatch, [DropMidStream(text=THIRD, after_chars=12), Text(FINAL)])

    assert "".join(_texts(frames, "message.delta")) == THIRD[:12] + FINAL
    assert _texts(frames, "message.interim") == []
    assert complete["text"].startswith(THIRD[:12]) and complete["text"].endswith(FINAL)
    assert complete["text"].count(FINAL) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("last", ["", "[SILENT]"])
async def test_a_turn_with_no_final_reply_ends_with_the_last_line_written(monkeypatch, last):
    script = [ToolCall("todo_list", {}, text=OPENING), ToolCall("todo_list", {}, text=SECOND), Text(last)]
    frames, complete, result, _ = await _local_turn(monkeypatch, script)

    assert _texts(frames, "message.interim") == []
    assert complete["text"] == SECOND
    assert _history_replies(result) == [SECOND]


@pytest.mark.asyncio
@pytest.mark.parametrize("policy", ["first", "true", "false"])
@pytest.mark.parametrize("platform", [Platform.TELEGRAM, Platform.DISCORD, Platform.SLACK])
async def test_a_chat_gets_the_text_beside_an_approval_before_its_card_and_no_other_line(monkeypatch, platform, policy):
    import gateway.run as gateway_run
    from approval import gate
    from approval.gateway_wait import _await_gateway_decision
    from run_agent import AIAgent
    from tools import toolsets

    tools_for, run_tools = toolsets._get_platform_tools, AIAgent._execute_tool_calls
    monkeypatch.setattr(toolsets, "_get_platform_tools", lambda config, _, *args, **kw: tools_for(config, "cli", *args, **kw))
    home, key = Path(os.environ["HERMES_HOME"]), f"agent:main:{platform.value}:dm:c1"
    adapter, at_card = ProgressCaptureAdapter(platform=platform), []

    def card(_session, _generation, route, data, **_):
        at_card.append([call["content"] for call in adapter.sent])
        gate.resolve_gateway_approval(route, "once", request_id=data["request_id"])

    authority = MagicMock()
    authority.sessions = {"sid": MagicMock()}
    authority.persistence.aio.admissions.list = AsyncMock(return_value=[])
    authority.db.get_session.return_value = {"runtime_generation": 1}
    authority.logical_owner.return_value = "sid"
    authority.register_approval.side_effect = card
    rounds = []

    def second_round_asks(agent, *args, **kwargs):
        rounds.append(1)
        if len(rounds) == 2:
            _await_gateway_decision(key, gate._gateway_notify_cbs[key], {"command": "remove it", "pattern_keys": ["x"]})
        return run_tools(agent, *args, **kwargs)

    monkeypatch.setattr(AIAgent, "_execute_tool_calls", second_round_asks)
    source = SessionSource(platform=platform, chat_id="c1", user_id="u", chat_type="dm")
    with FakeLLMServer(_narrated_turn()) as srv:
        write_hermes_home(home, srv.base_url, extra_config=_CONFIG.format(policy=policy))
        monkeypatch.setattr(gateway_run, "_hermes_home", home)
        monkeypatch.setattr(gateway_run, "_resolve_runtime_agent_kwargs", lambda: {
            "api_key": "sk-fake-e2e", "base_url": srv.base_url, "provider": "custom",
            "api_mode": "chat_completions"})
        runner = _make_runner(adapter)
        runner.session_authority = authority
        result = await runner._run_agent(message="tidy up", context_prompt="", history=[], source=source,
                                         session_id="sid", session_key=key)

    assert at_card == [[SECOND]]
    assert [call["content"] for call in adapter.sent] == [SECOND]
    assert result["final_response"] == FINAL
    assert _holds(result["messages"], OPENING, SECOND, THIRD) == [SECOND]
