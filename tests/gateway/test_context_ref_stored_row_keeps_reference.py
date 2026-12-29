"""An ``@file:`` reference expands for the model only: the stored user row (and so every sync, reload and
client echo built from it) keeps the reference as typed, and later turns replay the content from the
row's ``api_content`` sidecar.
"""
import pytest

from agent.session_persistence import durable_user_row_content
from agent.turn_context import substitute_api_content
from gateway.config import GatewayConfig, Platform
from gateway.platforms.event import MessageEvent
from gateway.run import GatewayRunner
from gateway.session import SessionSource

BODY = "SYNTHETIC-FILE-BODY-123"
REFERENCE = "summarize @file:notes.txt"


@pytest.fixture
def runner(tmp_path, monkeypatch):
    (tmp_path / "notes.txt").write_text(BODY, encoding="utf-8")
    monkeypatch.setenv("TERMINAL_CWD", str(tmp_path))
    runner = object.__new__(GatewayRunner)
    runner.config = GatewayConfig(platforms={})
    runner.adapters = {}

    async def _context_length(_source, _session_key):
        return 128_000

    monkeypatch.setattr(runner, "_inbound_model_context_length", _context_length, raising=False)
    return runner


async def _turn(runner, text):
    source = SessionSource(platform=Platform.API_SERVER, chat_id="chat-1")
    event = MessageEvent(text=text, source=source, message_id="m-1")
    model_text = await runner._prepare_inbound_message_text(event=event, source=source, history=[], session_key="key")
    return runner._hmwa_apply_message_timestamp(event, model_text)


@pytest.mark.asyncio
async def test_the_model_gets_the_content_and_the_stored_row_keeps_the_reference(runner):
    model_text, stored, _ts = await _turn(runner, REFERENCE)
    assert BODY in model_text
    assert stored == REFERENCE


@pytest.mark.asyncio
async def test_a_missing_file_keeps_the_reference_and_tells_only_the_model(runner):
    model_text, stored, _ts = await _turn(runner, "summarize @file:gone.txt")
    assert "not found" in model_text
    assert stored == "summarize @file:gone.txt"


@pytest.mark.asyncio
async def test_a_plain_message_is_stored_unchanged(runner):
    model_text, stored, _ts = await _turn(runner, "no references here, mail me at a@b.c")
    assert model_text == stored == "no references here, mail me at a@b.c"


@pytest.mark.asyncio
async def test_a_later_turn_replays_the_content_without_putting_it_in_the_stored_row(runner):
    model_text, stored, _ts = await _turn(runner, REFERENCE)
    agent = type("Agent", (), {"_persist_user_message_override": stored})()
    row = {"role": "user", "content": model_text}
    content, api_content = durable_user_row_content(agent, row, model_text, None)
    assert content == REFERENCE
    replayed = {"role": "user", "content": content, "api_content": api_content}
    assert BODY in substitute_api_content(replayed) and replayed["content"] != content
    assert BODY not in content


@pytest.mark.asyncio
async def test_a_queued_followup_stores_the_reference_too(runner):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, MagicMock

    source = SessionSource(platform=Platform.API_SERVER, chat_id="chat-1")
    event = MessageEvent(text=REFERENCE, source=source, message_id="m-2")
    model_text = await runner._prepare_inbound_message_text(event=event, source=source, history=[], session_key="key")
    assert BODY in model_text

    runner._MAX_INTERRUPT_DEPTH = 8
    runner._is_session_run_current = MagicMock(return_value=True)
    runner._run_agent = AsyncMock(return_value={"final_response": "done", "messages": []})
    runner._run_agent_deliver_first_response = AsyncMock()
    runner._is_goal_continuation_event = MagicMock(return_value=False)
    runner._session_key_for_source = MagicMock(return_value="key")
    runner._prepare_profile_scoped_inbound_message_text = AsyncMock(return_value=model_text)
    runner._reply_anchor_for_event = MagicMock(return_value=None)
    runner._delivery_adapter_for = MagicMock(return_value=None)
    runner._refresh_agent_cache_message_count = AsyncMock()
    turn_ctx = SimpleNamespace(
        source=source, session_id="sid", session_key="key", run_generation=1, _interrupt_depth=0, history=[],
        _status_thread_metadata=None, context_prompt=None, result_holder=[None])

    await GatewayRunner._run_agent_queued_followup(
        runner, turn_ctx, adapter=None, pending=REFERENCE, pending_event=event,
        response="resp", result={"interrupted": True, "messages": []}, stream_task=None)

    kwargs = runner._run_agent.await_args.kwargs
    assert BODY in kwargs["message"]
    assert kwargs["persist_user_message"] == REFERENCE
