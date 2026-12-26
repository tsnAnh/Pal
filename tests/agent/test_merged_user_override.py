"""An unanswered request stays its own row beside the current turn's override and exact wire sidecar."""

import pytest

from agent.agent_runtime_helpers import drop_thinking_only_and_merge_users
from agent.message_metadata import TYPED_ASK
from session_rules.turns import repair_message_sequence
from agent.session_persistence import SessionPersistenceMixin, _db_flush_row
from agent.transcript_repair import sync_flushed_message_markers


def _agent_persisting(override, idx):
    agent = object.__new__(SessionPersistenceMixin)
    agent._persist_user_message_idx = idx
    agent._persist_user_message_override = override
    agent._persist_user_message_timestamp = None
    agent._persist_user_message_platform_id = None
    return agent


def test_replay_flush_row_keeps_prefix_and_exact_api_sidecar():
    from gateway.message_timestamps import strip_leading_message_timestamps

    wire = "[2026-04-13T17:02:06+0200] can you also run the smoke tests"
    clean, _epoch = strip_leading_message_timestamps(wire)
    messages = [
        {"role": "assistant", "content": "previous response"},
        {"role": "user", "content": "please deploy build 42 to staging"},
        {"role": "user", "content": wire},
    ]
    assert repair_message_sequence(None, messages) == 0
    assert drop_thinking_only_and_merge_users(messages)[1]["content"] == f"please deploy build 42 to staging\n\n{wire}"
    agent = _agent_persisting(clean, 2)
    row = _db_flush_row(agent, messages[2], True)
    assert row["content"] == "can you also run the smoke tests"
    assert row["api_content"] == wire
    agent._apply_persist_user_message_override(messages)
    assert [m["content"] for m in messages[1:]] == [
        "please deploy build 42 to staging", "can you also run the smoke tests"]


def test_empty_gateway_timestamp_turn_preserves_all_unanswered_rows_on_live_and_replay():
    from gateway.message_timestamps import strip_leading_message_timestamps

    clean, _epoch = strip_leading_message_timestamps("[2026-04-13T17:02:06+0200]")
    assert clean == ""
    for prior in (("request R",), ("request R", "request U")):
        messages = [{"role": "assistant", "content": "previous response"}]
        messages.extend({"role": "user", "content": text} for text in prior)
        messages.append({"role": "user", "content": clean})
        assert repair_message_sequence(None, messages) == 0
        assert drop_thinking_only_and_merge_users(messages)[1]["content"] == "\n\n".join(prior)
        last = len(messages) - 1
        agent = _agent_persisting(clean, last)
        agent._apply_persist_user_message_override(messages)
        assert [m["content"] for m in messages[1:]] == [*prior, ""]
        assert _db_flush_row(agent, messages[last], True)["content"] == ""
        assert [_db_flush_row(agent, m, False)["content"] for m in messages[1:last]] == list(prior)
        assert _db_flush_row(_agent_persisting("later", last), messages[last], True)["content"] == "later"


_STORED_IMAGE_TURN = "first ask\n[screenshot]\n\nPLUGIN NOTE"  # a reloaded stamped multimodal row


@pytest.mark.parametrize("folded", ["text", "text-unloaded", "empty", None],
                         ids=["fold-drops-stamp", "fold-without-loaded-metadata", "empty-fold-keeps-stamp", "rewrite-keeps-stamp"])
def test_a_folded_rows_flush_removes_its_stored_stamp_and_keeps_a_reaction(tmp_path, monkeypatch, folded):
    """A row-addressed flush rewrites only owned columns, so a fold's dropped stamp would come back on reload
    (previous_message would name only the first ask); the rewrite removes it, keeping a concurrent reaction.
    A rewrite of the same content leaves it, even from a live dict that lacks the row's metadata."""
    from types import SimpleNamespace
    from persistence.conversation.messages import NewMessage, stamp_live
    from persistence_assembly import open_persistence, profile_scope
    from agent.conversation_compression import _merge_anchor_into_user_message
    from agent.turn_context import _previous_user_message_text
    from tests.fixtures.storage_read import conversation, message_reactions
    from tests.fixtures.storage_seed import seed_session

    def append_batch(rows):  # the batch append, stamping each dict with the state the write gave its row
        stamp_live(rows, db.messages.append_batch("s1", [NewMessage.from_live(r) for r in rows]))

    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    db = open_persistence(profile_scope(home=tmp_path))
    seed_session(db, "s1", "test")
    row = {"role": "user", "content": _STORED_IMAGE_TURN, "display_metadata": {TYPED_ASK: "first ask"}}
    append_batch([row])
    db.messages.set_reaction("s1", row["_row_id"], "👍", author="user")
    if folded:
        _merge_anchor_into_user_message(row, {"role": "user", "content": "" if folded == "empty" else "second ask"})
    merged = [row, {"role": "assistant", "content": "x"}]
    if folded == "text-unloaded":  # the flush hands stored metadata back to a dict that never loaded it
        merged[0]["display_metadata"] = None
    if not folded:  # an owned column changes, content stays; this live dict never loaded the row's metadata
        merged[0]["finish_reason"] = "stop"
        merged[0].pop("display_metadata")
    agent = SimpleNamespace(_persist_user_message_override=None, _persist_user_message_idx=None)
    flushed = [{**_db_flush_row(agent, m, False), **{k: v for k, v in m.items() if k.startswith("_")}} for m in merged]
    append_batch(flushed)
    sync_flushed_message_markers(merged, flushed)  # what the agent flush hands back to its live dicts

    reloaded = conversation(db, "s1")
    assert message_reactions(db, "s1", row["_row_id"])
    if folded:  # restart parity: the reloaded row and the live one after the flush read the same
        assert _previous_user_message_text(reloaded) == _previous_user_message_text(merged)
    if folded in ("text", "text-unloaded"):
        assert TYPED_ASK not in reloaded[0]["display_metadata"]
    else:
        assert reloaded[0]["display_metadata"][TYPED_ASK] == "first ask"
