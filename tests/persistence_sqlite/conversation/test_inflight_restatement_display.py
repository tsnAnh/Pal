"""A request the compressor restates after a handoff is model-facing: no client transcript shows it.

Compaction mid-turn re-states the still-unfinished request (a /steer's wrapped marker included) behind a
replay header, as its own row or merged onto the summary carrier. The owner's real message already sits in
the transcript as its own row, so the restatement must paint nothing: not the header, not the wrapper, not a
second copy of the words. Real SQLite store, real compressor, the same projections session.resume, stored
reads and the REST transcript use.
"""
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from agent.conversation_compression import _fold_todo_snapshot
from agent.context_compressor import _INFLIGHT_TASK_REPLAY_HEADER, ContextCompressor
from agent.message_metadata import INFLIGHT_TASK_RESTATEMENT
from agent.prompt_builder import STEER_MARKER_OPEN, steer_user_row
from hermes_cli.web_routers.sessions import _project_for_display
from persistence.sqlite.conversation._store.messages import (
    append_messages_batch, archive_and_compact, get_messages_as_conversation,
)
from persistence.sqlite.conversation._store.sessions import create_session
from persistence.sqlite.conversation._store.timeline import get_session_timeline
from tools.todo_tool import TODO_INJECTION_HEADER
from tui_gateway.server import _history_to_messages

STEER_WORDS = "merge roi do, #207 close di"
FIRST_ASK = "please do the big thing"


def _compressor(protect_first_n):
    with patch("agent.context_compressor.get_model_context_length", return_value=100_000):
        compressor = ContextCompressor(model="test", quiet_mode=True, protect_first_n=protect_first_n, protect_last_n=2)
    compressor.tail_token_budget = 60
    return compressor


def _compact(compressor, rows):
    response = MagicMock()
    response.choices = [MagicMock()]
    response.choices[0].message.content = "## Summary\nRan the steps."
    with patch("agent.context_compressor.call_llm", return_value=response):
        return compressor.compress(rows, current_tokens=200_000, force=True)


def _steps(first, count, ts):
    rows = []
    for i in range(first, first + count):
        call = {"id": f"c{i}", "type": "function", "function": {"name": "terminal", "arguments": "{}"}}
        rows.append({"role": "assistant", "content": f"step {i}", "tool_calls": [call], "timestamp": ts + i})
        rows.append({"role": "tool", "tool_call_id": f"c{i}", "content": f"out {i} " + "x" * 400, "timestamp": ts + i + 0.5})
    return rows


def _seed(backend, scope, *, acknowledged):
    holder = backend.open(scope).holder()
    create_session(holder, "s", source="test")
    steer = {**steer_user_row(STEER_WORDS), "timestamp": 500.0}
    ack = [{"role": "assistant", "content": "on it", "timestamp": 3.0}] if acknowledged else []
    append_messages_batch(holder, "s", [
        {"role": "system", "content": "sys", "timestamp": 1.0},
        {"role": "user", "content": FIRST_ASK, "timestamp": 2.0},
        *ack, *_steps(0, 30, 10.0), steer, *_steps(100, 3, 600.0),
    ])
    return holder


class _TodoStore:
    snapshot = f"{TODO_INJECTION_HEADER}\n- [>] merge the PR\n\n[Skills were pruned: reload them before continuing]"

    def format_for_injection(self):
        return self.snapshot

    def has_items(self):
        return True


def _compact_session(holder, protect_first_n, *, todo=False):
    stored = get_messages_as_conversation(holder, "s", include_row_ids=True)
    compressed = _compact(_compressor(protect_first_n), stored)
    if todo:
        _fold_todo_snapshot(SimpleNamespace(_todo_store=_TodoStore()), compressed)
    archive_and_compact(holder, "s", compressed)


def _shown(holder):
    return get_messages_as_conversation(holder, "s", include_ancestors=True, include_compacted=True)


def _user_texts(rows):
    return [row["text"] for row in _history_to_messages(rows) if row["role"] == "user"]


def _assert_owner_sees_the_steer_once(holder):
    texts = _user_texts(_shown(holder))
    assert texts == [FIRST_ASK, STEER_WORDS], texts
    rest = [row for row in _project_for_display(_shown(holder))
            if row["role"] == "user" and row.get("display_kind") != "hidden"]
    rest_text = " ".join(str(row.get("display_content") or row["content"]) for row in rest)
    assert _INFLIGHT_TASK_REPLAY_HEADER not in rest_text
    assert rest_text.count(STEER_WORDS) == 1
    previews = [entry["preview"] for entry in get_session_timeline(holder, "s")["entries"]]
    assert previews == [FIRST_ASK, STEER_WORDS], previews


@pytest.mark.parametrize("acknowledged, layout", [(False, "standalone row"), (True, "merged onto the carrier")])
def test_restated_steer_is_not_shown(backend, scope_a, acknowledged, layout):
    holder = _seed(backend, scope_a, acknowledged=acknowledged)
    _compact_session(holder, 3 if acknowledged else 2)

    model_rows = get_messages_as_conversation(holder, "s")
    restated = [row for row in model_rows if _INFLIGHT_TASK_REPLAY_HEADER in str(row["content"])]
    steers = [row for row in restated if STEER_MARKER_OPEN in row["content"]]
    asks = [row for row in restated if FIRST_ASK in str(row.get("api_content"))]
    assert len(steers) == 1, layout
    assert len(asks) == (0 if acknowledged else 1), layout
    assert all(row in steers or row in asks for row in restated), layout
    assert bool((steers[0].get("display_metadata") or {}).get(INFLIGHT_TASK_RESTATEMENT)) is (not acknowledged), layout

    _assert_owner_sees_the_steer_once(holder)


@pytest.mark.parametrize("acknowledged", [False, True])
def test_restated_steer_stays_hidden_across_repeated_compactions(backend, scope_a, acknowledged):
    holder = _seed(backend, scope_a, acknowledged=acknowledged)
    protect_first_n = 3 if acknowledged else 2
    _compact_session(holder, protect_first_n)
    append_messages_batch(holder, "s", _steps(200, 30, 900.0))
    _compact_session(holder, protect_first_n)

    rows = get_messages_as_conversation(holder, "s")
    assert sum(_INFLIGHT_TASK_REPLAY_HEADER in str(row["content"]) for row in rows) == 1
    _assert_owner_sees_the_steer_once(holder)


@pytest.mark.parametrize("acknowledged", [False, True])
def test_todo_snapshot_beside_a_restated_steer_is_not_shown(backend, scope_a, acknowledged):
    holder = _seed(backend, scope_a, acknowledged=acknowledged)
    _compact_session(holder, 3 if acknowledged else 2, todo=True)

    rows = get_messages_as_conversation(holder, "s")
    assert any(TODO_INJECTION_HEADER in str(row["content"]) for row in rows)
    shown = " ".join(row["text"] for row in _history_to_messages(_shown(holder)) if row["role"] == "user")
    assert TODO_INJECTION_HEADER not in shown
    assert "Skills were pruned" not in shown
    _assert_owner_sees_the_steer_once(holder)


def test_a_user_pasting_the_replay_header_keeps_the_message(backend, scope_a):
    holder = backend.open(scope_a).holder()
    create_session(holder, "s", source="test")
    pasted = f"{_INFLIGHT_TASK_REPLAY_HEADER}\nthis is a pasted log"
    append_messages_batch(holder, "s", [{"role": "user", "content": pasted, "timestamp": 1.0}])

    assert _user_texts(_shown(holder)) == [pasted]
