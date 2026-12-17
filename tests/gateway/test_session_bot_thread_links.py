import json
from types import SimpleNamespace

import pytest

from gateway.session_bot_thread_links import project_links
from gateway.session_legacy_db import authority_session_db
from persistence_assembly import open_persistence, profile_scope
from tests.fixtures.storage_seed import seed_messages, seed_session
from tools import bot_thread_identity as identity
from tools import bot_thread_ledger as ledger

DELIVERY = "a" * 64
BETA = identity.CounterpartRef(
    lane=identity.Lane.local, origin="", profile="beta", handle="beta", display_name="Beta")


@pytest.fixture
def home(tmp_path):
    return tmp_path


def _send(store, session_id, home, *, process_id):
    call = f"call_{process_id}"
    seed_messages(store, session_id, {"role": "assistant", "content": "", "tool_calls": [{
        "id": call, "type": "function",
        "function": {"name": "message_agent", "arguments": json.dumps({"target": "beta", "message": "hi"})}}]},
        {"role": "tool", "tool_call_id": call, "content": json.dumps({
            "status": "queued", "delivery_id": DELIVERY, "to": "@beta", "process_id": process_id})})
    key = ledger.ExchangeKey.of(ledger.Direction.outbound, DELIVERY)
    ledger.record_message(home, key, BETA, "hi", status=ledger.Status.delivered, anchor_session_id=session_id)


def _links(db, home, session_id):
    return project_links(db, [session_id], ledger.anchored_exchanges(home, [session_id]))


def _view(store):
    return authority_session_db(SimpleNamespace(persistence=store))


def test_an_exchange_stays_linked_after_compaction_archives_its_rows(home):
    store = open_persistence(profile_scope(home=home))
    db = _view(store)
    try:
        seed_session(store, "chat", "cli")
        _send(store, "chat", home, process_id="proc_1")
        [live] = _links(db, home, "chat")
        db._execute_write(lambda conn: conn.execute(
            "UPDATE messages SET active = 0, compacted = 1 WHERE session_id = 'chat'"))
        seed_messages(store, "chat", {"role": "assistant", "content": "Summary of the earlier conversation."})
        [archived] = _links(db, home, "chat")
        assert (archived.anchor_uid, [row.uid for row in archived.covered]) == (
            live.anchor_uid, [row.uid for row in live.covered])
    finally:
        store.close()


def test_an_undone_exchange_is_not_linked(home):
    store = open_persistence(profile_scope(home=home))
    db = _view(store)
    try:
        seed_session(store, "chat", "cli")
        _send(store, "chat", home, process_id="proc_1")
        db._execute_write(lambda conn: conn.execute(
            "UPDATE messages SET active = 0, compacted = 0 WHERE session_id = 'chat'"))
        assert _links(db, home, "chat") == []
    finally:
        store.close()
