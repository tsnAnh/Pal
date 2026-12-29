"""A stored row that joined a user turn after a folded todo snapshot keeps that turn at the next
compaction boundary (#137652).

Earlier builds joined the next user message onto a row that already carried a snapshot, and such rows are
still on disk. The stale-snapshot strip used to cut from the header to the end of the content, deleting
that joined message.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from agent.conversation_compression import _fold_todo_snapshot
from tools.todo_tool import TODO_INJECTION_HEADER, TodoStore


def _agent():
    store = TodoStore()
    # A blank line and the footer text inside a task must not end the block.
    store.write([{"id": "1", "content": "step one\n\nstep two: quote [End of preserved task list] here",
                  "status": "in_progress"}])
    return SimpleNamespace(_todo_store=store, _repair_message_sequence=lambda rows: None)


def _boundary_then_stored_join(agent, rows, followup):
    _fold_todo_snapshot(agent, rows)
    rows[-1] = {**rows[-1], "content": f"{rows[-1]['content']}\n\n{followup}"}
    return rows


def test_user_turn_merged_after_a_snapshot_survives_the_next_boundary():
    agent = _agent()
    # Snapshot folded into the trailing user row, then a joined follow-up.
    rows = _boundary_then_stored_join(agent, [{"role": "user", "content": "first request"}], "SECOND: update the docs")
    _fold_todo_snapshot(agent, rows)
    content = rows[-1]["content"]
    assert content.startswith("first request\n\nSECOND: update the docs\n\n" + TODO_INJECTION_HEADER)
    # The stale block is replaced, never stacked.
    assert content.count(TODO_INJECTION_HEADER) == 1 and content.count("step two") == 1

    # A standalone snapshot row that absorbed the next prompt keeps the prompt.
    rows = _boundary_then_stored_join(
        agent, [{"role": "user", "content": "go"}, {"role": "assistant", "content": "ok"}], "NEXT PROMPT"
    )
    rows.append({"role": "assistant", "content": "working"})
    _fold_todo_snapshot(agent, rows)
    assert [row["role"] for row in rows] == ["user", "assistant", "user", "assistant", "user"]
    assert rows[2]["content"] == "NEXT PROMPT" and "_todo_snapshot_synthetic" not in rows[2]


@pytest.mark.parametrize(
    ("task", "followup"),
    [
        # A footer line inside a multiline task must not end the block: the rest of a task that is
        # completed by the next boundary would otherwise stay behind as stale instructions.
        ("check\n[End of preserved task list]\nSTALE: delete the build dir", "SECOND"),
        # The merged user text keeps its own bytes; only the separator goes.
        ("step one", "    indented_code()\n"),
    ],
)
def test_next_boundary_removes_the_whole_block_and_keeps_the_followup_bytes(task, followup):
    store = TodoStore()
    store.write([{"id": "1", "content": task, "status": "in_progress"}])
    agent = SimpleNamespace(_todo_store=store, _repair_message_sequence=lambda rows: None)
    rows = _boundary_then_stored_join(agent, [{"role": "user", "content": "first request"}], followup)
    store.write([{"id": "1", "content": task, "status": "completed"},
                 {"id": "2", "content": "next step", "status": "pending"}])
    _fold_todo_snapshot(agent, rows)
    content = rows[-1]["content"]
    assert content.startswith(f"first request\n\n{followup}\n\n{TODO_INJECTION_HEADER}\n- [ ] 2. next step")
    assert content.count(TODO_INJECTION_HEADER) == 1 and "STALE" not in content


@pytest.mark.parametrize("request_text", ["Explain `{}` and keep this exact ending.", "{} is the string to search"])
def test_literal_header_before_a_real_snapshot_survives_refresh(request_text):
    agent = _agent()
    request = request_text.format(TODO_INJECTION_HEADER)
    rows = [{"role": "user", "content": request}]
    _fold_todo_snapshot(agent, rows)
    assert len(rows) == 1
    assert rows[0]["content"].startswith(request + "\n\n" + TODO_INJECTION_HEADER)
    agent._todo_store.write([{"id": "1", "content": "step one", "status": "completed"}])
    _fold_todo_snapshot(agent, rows)
    assert rows == [{"role": "user", "content": request}]


def test_inline_header_in_merged_prefix_does_not_hide_a_later_snapshot():
    agent = _agent()
    request = f"Explain {TODO_INJECTION_HEADER} please"
    rows = [{"role": "user", "content": f"{request}\n\nfollowup"}]
    original = rows[0]["content"]
    _fold_todo_snapshot(agent, rows)
    assert "step one" in rows[0]["content"]
    agent._todo_store.write([{"id": "1", "content": "step one", "status": "completed"}])
    _fold_todo_snapshot(agent, rows)
    assert rows[0]["content"] == original


def test_timestamped_legacy_snapshot_preserves_merged_request():
    from agent.compaction._scaffolding import _strip_stale_todo_snapshot

    legacy = f"[Sun 2025-06-15 15:06:40 UTC] {TODO_INJECTION_HEADER}\n- [>] stale"
    result = _strip_stale_todo_snapshot(f"{legacy}\n\nnext request")
    assert result.endswith("next request") and "stale" not in result


def test_timestamped_gateway_snapshot_refresh_keeps_only_the_followup_and_current_list():
    from gateway.run import _build_gateway_agent_history

    agent = _agent()
    rows = _boundary_then_stored_join(agent, [{"role": "assistant", "content": "ok"}], "follow up")
    rows[-1]["timestamp"] = 1750000000
    replay, _ = _build_gateway_agent_history(rows, inject_timestamps=True)
    assert not replay[-1]["content"].startswith(TODO_INJECTION_HEADER)
    for _ in range(2):
        _fold_todo_snapshot(agent, replay)
        assert replay[-1]["content"].count(TODO_INJECTION_HEADER) == 1
        assert "follow up" in replay[-1]["content"]
