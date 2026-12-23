import json
from types import SimpleNamespace

import pytest

from gateway import clarify_answer_message
from gateway.session_bot_thread_controls import _links_result
from gateway.session_bot_thread_links import project_links
from gateway.session_legacy_db import authority_session_db
from gateway.session_timeline import load_timeline
from persistence_assembly import open_persistence, profile_scope
from tests.fixtures.storage_seed import seed_messages, seed_session
from tools import bot_thread_identity as identity
from tools import bot_thread_ledger as ledger

DELIVERY = "a" * 64
BETA = identity.CounterpartRef(
    lane=identity.Lane.local, origin="", profile="beta", handle="beta", display_name="Beta")
SECOND = "b" * 64
GAMMA = identity.CounterpartRef(
    lane=identity.Lane.local, origin="", profile="gamma", handle="gamma", display_name="Gamma")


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
    return project_links(db, home, [session_id])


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


def _inbound(home, delivery_id, *, anchor):
    key = ledger.ExchangeKey.of(ledger.Direction.inbound, delivery_id)
    ledger.record_message(home, key, BETA, "ping", status=ledger.Status.delivered, anchor_session_id=anchor)


def test_an_inbound_message_links_in_the_chat_that_holds_its_row_after_a_session_reset(home):
    store = open_persistence(profile_scope(home=home))
    db = _view(store)
    try:
        seed_session(store, "before-reset", "cli", end_reason="session_reset")
        seed_session(store, "after-reset", "cli", parent_session_id="before-reset")
        seed_messages(store, "after-reset", {"role": "user", "content": "Message from Beta (@beta): ping",
                                             "platform_message_id": f"bot:{DELIVERY}",
                                             "display_kind": "internal_notification"})
        _inbound(home, DELIVERY, anchor="before-reset")
        [link] = _links_result(db, home, "after-reset", 10)["links"]
        assert (link["kind"], link["exchange_id"]) == ("message_from", f"in:{DELIVERY}")
        assert link["covered_uids"] == [link["anchor_uid"]]
    finally:
        store.close()


def test_a_fan_out_send_links_every_exchange_to_its_tool_row(home):
    store = open_persistence(profile_scope(home=home))
    db = _view(store)
    try:
        seed_session(store, "chat", "cli")
        seed_messages(store, "chat", {"role": "assistant", "content": "", "tool_calls": [{
            "id": "call_1", "type": "function",
            "function": {"name": "message_agent", "arguments": json.dumps({"target": "beta,gamma", "message": "hi"})}}]},
            {"role": "tool", "tool_call_id": "call_1", "content": json.dumps({
                "status": "queued", "process_id": "proc_1", "fan_out": [
                    {"to": "@beta", "status": "queued", "delivery_id": DELIVERY},
                    {"to": "@gamma", "status": "queued", "delivery_id": SECOND}]})})
        for delivery_id, counterpart in ((DELIVERY, BETA), (SECOND, GAMMA)):
            ledger.record_message(home, ledger.ExchangeKey.of(ledger.Direction.outbound, delivery_id), counterpart,
                                  "hi", status=ledger.Status.delivered, anchor_session_id="chat")
        links = _links_result(db, home, "chat", 10)["links"]
        assert [(link["kind"], link["exchange_id"]) for link in links] == [
            ("messaged", f"out:{DELIVERY}"), ("messaged", f"out:{SECOND}")]
        tool_uid = links[0]["anchor_uid"]
        assert all(tool_uid in link["covered_uids"] for link in links)
    finally:
        store.close()


@pytest.mark.parametrize("closing", ["Asked beta.", "NO_REPLY"])
def test_a_send_shows_on_the_timeline_tool_row_its_link_anchors_on(home, closing):
    store = open_persistence(profile_scope(home=home))
    db = _view(store)
    try:
        seed_session(store, "chat", "cli")
        seed_messages(store, "chat", {"role": "user", "content": "ask beta"})
        _send(store, "chat", home, process_id="proc_1")
        seed_messages(store, "chat", {"role": "assistant", "content": closing})
        [link] = _links(db, home, "chat")
        entries = load_timeline(str(home), store.messages, "chat", str(home)).entries
        assert [tool.get("uid") for entry in entries for tool in entry.get("tools", ())] == [link.anchor_uid]
    finally:
        store.close()


@pytest.mark.parametrize("opener", [
    clarify_answer_message.compose("cq-0123456789abcdef", "a scheduled job", "Ship it?", "Yes", 0, False),
    "[message_agent outcome from the scheduled job \"digest\", not your user.]\n\nOutcome: @beta answered."])
def test_a_bot_message_link_leaves_the_reply_to_the_owner_visible(home, opener):
    store = open_persistence(profile_scope(home=home))
    db = _view(store)
    try:
        seed_session(store, "chat", "cli")
        seed_messages(store, "chat",
                      {"role": "user", "content": "Message from 🤖 Beta (@beta): ping",
                       "platform_message_id": f"bot:{DELIVERY}", "display_kind": "internal_notification"},
                      {"role": "assistant", "content": "pong"},
                      {"role": "user", "content": opener,
                       "platform_message_id": f"bot:{SECOND}", "display_kind": "internal_notification"},
                      {"role": "assistant", "content": "Done, as you chose."})
        _inbound(home, DELIVERY, anchor="chat")
        [link] = _links(db, home, "chat")
        assert [row.role for row in link.covered] == ["user", "assistant"]
    finally:
        store.close()
