"""``display.interim_assistant_messages: first``: an owner's turn reaches the viewer as one opening
message and the whole final reply, while the model-facing transcript stays what ``true`` sends.

Real ``GatewayRunner._run_agent`` on a ``LOCAL`` source, a recording session authority (the viewers'
event stream), a real ``AIAgent`` and a loopback model.
"""

import os
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from gateway.config import Platform, StreamingConfig
from gateway.session import SessionSource
from gateway.session_controls import visible_projection
from gateway.session_local import LocalSessionAdapter
from gateway.session_results import execution_result
from gateway.session_settlement_recovery import completion_payload
from gateway.session_timeline_entries import timeline_entries
from tests.fakes.fake_llm_provider import DropMidStream, FakeLLMServer, Text, ToolCall, write_hermes_home
from tests.gateway.test_run_progress_topics import _make_runner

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


async def _local_turn(monkeypatch, script, *, policy="first", **turn_kwargs):
    import gateway.run as gateway_run

    home = Path(os.environ["HERMES_HOME"])
    authority = MagicMock()
    authority.sessions = {"sid": MagicMock()}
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


@pytest.mark.asyncio
async def test_an_owner_turn_reaches_the_viewer_as_the_opening_and_the_whole_final(monkeypatch):
    frames, complete, _, _ = await _local_turn(monkeypatch, _narrated_turn())

    assert _texts(frames, "message.interim") == [OPENING]
    assert _texts(frames, "message.delta") == []
    assert complete["text"] == FINAL


@pytest.mark.asyncio
async def test_history_shows_what_the_viewer_saw_and_the_model_reads_what_it_always_did(monkeypatch):
    _, _, result, requests = await _local_turn(monkeypatch, _narrated_turn())
    _, _, _, every_interim = await _local_turn(monkeypatch, _narrated_turn(), policy="true")

    assert _history_replies(result) == [OPENING, FINAL]
    assert _timeline_replies(result) == [OPENING, FINAL]
    assert requests == every_interim


@pytest.mark.asyncio
async def test_a_process_completion_turn_reaches_the_viewer_as_the_final_only(monkeypatch):
    frames, complete, result, _ = await _local_turn(
        monkeypatch, [ToolCall("todo_list", {}, text=OPENING), Text(FINAL)],
        persist_user_display_kind="process_complete")

    assert _texts(frames, "message.interim") == []
    assert _texts(frames, "message.delta") == []
    assert complete["text"] == FINAL
    assert _history_replies(result) == [FINAL]


@pytest.mark.asyncio
async def test_interim_off_streams_no_tool_round_text(monkeypatch):
    frames, complete, result, _ = await _local_turn(monkeypatch, _narrated_turn(), policy="false")

    assert _texts(frames, "message.interim") == []
    assert _texts(frames, "message.delta") == []
    assert complete["text"] == FINAL
    assert _history_replies(result) == [FINAL]


@pytest.mark.asyncio
async def test_a_reply_cut_off_mid_stream_arrives_once_and_whole_with_no_partial_bubble(monkeypatch):
    frames, complete, _, _ = await _local_turn(
        monkeypatch, [DropMidStream(text=THIRD, after_chars=12), Text(FINAL)])

    assert _texts(frames, "message.delta") == []
    assert _texts(frames, "message.interim") == []
    assert complete["text"].startswith(THIRD[:12]) and complete["text"].endswith(FINAL)
    assert complete["text"].count(FINAL) == 1


@pytest.mark.asyncio
async def test_a_held_back_line_still_answers_when_the_follow_up_is_empty(monkeypatch):
    script = [ToolCall("todo_list", {}, text=OPENING), ToolCall("todo_list", {}, text=SECOND), Text("")]
    frames, complete, result, _ = await _local_turn(monkeypatch, script)

    assert _texts(frames, "message.interim") == [OPENING]
    assert complete["text"] == SECOND
    assert _history_replies(result) == [OPENING, SECOND]
