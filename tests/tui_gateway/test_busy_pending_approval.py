"""A chat message typed under a pending approval card leaves the card pending; only its own answer resolves it."""

from __future__ import annotations

import threading
import types

import pytest

from approval import gate as approval
from tools.approval_gateway_wait import _await_gateway_decision
from tui_gateway import server

KEY = "session-key"


@pytest.fixture
def pending_card():
    approval._gateway_queues.clear()
    cards, outcome = [], {}

    def wait():
        outcome.update(_await_gateway_decision(KEY, cards.append, {"command": "post", "pattern_key": "mcp_action:slack"}))

    thread = threading.Thread(target=wait, daemon=True)
    thread.start()
    for _ in range(200):
        if cards:
            break
        threading.Event().wait(0.01)
    assert cards, "the card never went out"
    yield cards[0], outcome, thread
    approval.resolve_gateway_approval(KEY, "deny", resolve_all=True)
    thread.join(timeout=5)
    approval._gateway_queues.clear()


def _session(agent):
    return {"agent": agent, "session_key": KEY, "history": [], "history_lock": threading.Lock(), "history_version": 0,
            "running": True, "transport": None, "attached_images": []}


def test_an_owner_message_under_a_pending_card_queues_and_leaves_the_card_pending(monkeypatch, pending_card):
    card, outcome, thread = pending_card
    monkeypatch.setattr(server, "_load_busy_input_mode", lambda: "interrupt")
    monkeypatch.setattr(server, "_session_compression_in_flight", lambda session: False)
    touched = []
    agent = types.SimpleNamespace(
        _supports_active_turn_redirect=True, redirect=lambda text: touched.append(("redirect", text)) or True,
        interrupt=lambda *args: touched.append(("interrupt", args)))
    session = _session(agent)

    reply = server._handle_busy_submit("r1", "sid", session, "why didn't you just send it", "ws-1")

    assert reply["result"]["status"] == "queued" and touched == []
    assert session["queued_prompt"]["text"] == "why didn't you just send it"
    assert approval.has_blocking_approval(KEY) and outcome == {}
    approval.resolve_gateway_approval(KEY, "once", request_id=card["request_id"])
    thread.join(timeout=5)
    assert outcome["choice"] == "once" and outcome["resolved"] is True


def test_the_cards_own_decline_still_resolves_it(pending_card):
    card, outcome, thread = pending_card
    approval.resolve_gateway_approval(KEY, "deny", request_id=card["request_id"])
    thread.join(timeout=5)
    assert outcome["choice"] == "deny"


def test_a_message_with_no_pending_card_still_redirects(monkeypatch):
    approval._gateway_queues.clear()
    monkeypatch.setattr(server, "_load_busy_input_mode", lambda: "interrupt")
    monkeypatch.setattr(server, "_session_compression_in_flight", lambda session: False)
    seen = []
    agent = types.SimpleNamespace(_supports_active_turn_redirect=True, redirect=lambda text: seen.append(text) or True)

    reply = server._handle_busy_submit("r1", "sid", _session(agent), "correction", "ws-1")

    assert reply["result"]["status"] == "redirected" and seen == ["correction"]
