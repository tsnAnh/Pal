from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from agent.message_metadata import PERSISTENCE_ONLY_MESSAGE_FIELDS
from agent.transports.chat_completions import ChatCompletionsTransport
from gateway.run import _build_gateway_agent_history
from persistence.conversation.messages import ConversationRequest, TranscriptRead, TranscriptView
from tests.fixtures.storage_seed import seed_messages, seed_session

_DELIVERY = "bot:" + "ab" * 32
_SESSION = "gateway-compaction"


def _aux_llm(**_kwargs):
    message = SimpleNamespace(content="## Goal\nEarlier numbered steps.", tool_calls=None)
    return SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason="stop")], model="aux", usage=None)


@pytest.fixture
def db(tmp_path):
    from persistence_assembly import open_persistence, profile_scope

    store = open_persistence(profile_scope(home=tmp_path))
    yield store
    store.close()


def _kept_turn():
    call = {"id": "call_1", "type": "function", "function": {"name": "read_file", "arguments": "{}"}}
    return [
        {"role": "user", "content": "delivered by another bot", "platform_message_id": _DELIVERY},
        {"role": "assistant", "content": "", "tool_calls": [call]},
        {"role": "tool", "tool_call_id": "call_1", "tool_name": "read_file", "content": "file body"},
        {"role": "assistant", "content": "reply to the bot"},
    ]


def _replay_view(db):
    stored = db.messages.read_conversation(_SESSION, ConversationRequest(repair_alternation=True))
    view, _observed = _build_gateway_agent_history([m.as_openai_message() for m in stored])
    return view


def _active_rows(db):
    page = db.messages.read_transcript(_SESSION, TranscriptRead(view=TranscriptView.ACTIVE, limit=100, latest=True))
    return {row.as_wire_row()["message_uid"]: row.as_wire_row() for row in page}


def test_rows_a_gateway_compaction_keeps_keep_their_platform_id_and_time(db, monkeypatch):
    from agent.conversation_compression import compress_context
    from run_agent import AIAgent

    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setattr("agent.context_compressor.call_llm", _aux_llm)
    seed_session(db, _SESSION, "desktop", model="test/model")
    older = [{"role": role, "content": f"older {n} " + "lorem ipsum " * 200}
             for n in range(6) for role in ("user", "assistant")]
    seed_messages(db, _SESSION, *(
        {**message, "timestamp": 1_700_000_000.0 + n} for n, message in enumerate(older + _kept_turn())))
    before = _active_rows(db)
    kept = list(before)[-len(_kept_turn()):]
    with patch("agent.process_bootstrap.OpenAI"):
        agent = AIAgent(api_key="test-key-1234567890", base_url="https://openrouter.ai/api/v1", model="test/model",
                        quiet_mode=True, persistence=db, session_id=_SESSION, skip_context_files=True,
                        skip_memory=True)
    agent.compression_in_place = True
    compressor = agent.context_compressor
    compressor.tail_mode, compressor.protect_first_n, compressor.protect_last_n = "legacy", 0, len(kept)
    compressor.summary_target_ratio, compressor.tail_token_budget = 0.01, None

    compress_context(agent, _replay_view(db), approx_tokens=100_000, system_message="sys")

    after = _active_rows(db)
    assert len(after) < len(before)
    assert [(after[uid]["platform_message_id"], after[uid]["timestamp"]) for uid in kept] == [
        (before[uid]["platform_message_id"], before[uid]["timestamp"]) for uid in kept]
    assert after[kept[0]]["platform_message_id"] == _DELIVERY


def test_replayed_row_bookkeeping_never_reaches_the_provider(db):
    seed_session(db, _SESSION, "desktop", model="test/model")
    seed_messages(db, _SESSION, *(
        {**message, "timestamp": 1_700_000_000.0 + n} for n, message in enumerate(_kept_turn())))

    outgoing = [{key: value for key, value in m.items() if key not in PERSISTENCE_ONLY_MESSAGE_FIELDS}
                for m in _replay_view(db)]
    wire = ChatCompletionsTransport().convert_messages(outgoing, model="test/model")

    assert [set(m) - {"role", "content", "tool_calls", "tool_call_id", "_db_persisted", "finish_reason"}
            for m in wire] == [set(), set(), set(), set()]
