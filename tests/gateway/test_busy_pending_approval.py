"""A chat message under a pending approval card queues instead of interrupting the turn that waits on it."""

import threading

import pytest

from gateway.config import GatewayConfig, Platform
from gateway.platforms.event import MessageEvent, MessageType
from gateway.run import GatewayRunner
from gateway.session import SessionSource
from approval import gate as approval
from tools.approval_gateway_wait import _await_gateway_decision

KEY = "key"


class _Agent:
    _supports_active_turn_redirect = True

    def __init__(self):
        self.redirected = []

    def redirect(self, text):
        self.redirected.append(text)
        return True


def _event():
    source = SessionSource(platform=Platform.TELEGRAM, chat_id="c", user_id="u", chat_type="dm")
    return MessageEvent(text="why didn't you just send it", message_type=MessageType.TEXT, source=source, message_id="m")


@pytest.mark.asyncio
async def test_a_message_under_a_pending_card_queues_and_the_card_stays_pending(tmp_path, monkeypatch):
    monkeypatch.setattr("gateway.run._hermes_home", tmp_path)
    approval._gateway_queues.clear()
    cards, outcome = [], {}
    waiter = threading.Thread(
        target=lambda: outcome.update(_await_gateway_decision(KEY, cards.append, {"command": "post", "pattern_key": "p"})),
        daemon=True)
    waiter.start()
    for _ in range(200):
        if cards:
            break
        threading.Event().wait(0.01)
    runner = GatewayRunner(config=GatewayConfig())
    agent = _Agent()
    try:
        settled = await runner._resolve_busy_steer_or_redirect(_event(), KEY, "interrupt", agent)
        assert settled.effective_mode == "queue" and not settled.redirected and agent.redirected == []
        assert approval.has_blocking_approval(KEY) and outcome == {}
    finally:
        approval.resolve_gateway_approval(KEY, "once", request_id=cards[0]["request_id"])
        waiter.join(timeout=5)
        approval._gateway_queues.clear()
    assert outcome["choice"] == "once"


@pytest.mark.asyncio
async def test_a_message_with_no_pending_card_still_redirects(tmp_path, monkeypatch):
    monkeypatch.setattr("gateway.run._hermes_home", tmp_path)
    approval._gateway_queues.clear()
    runner = GatewayRunner(config=GatewayConfig())
    agent = _Agent()
    settled = await runner._resolve_busy_steer_or_redirect(_event(), KEY, "interrupt", agent)
    assert settled.redirected is True and agent.redirected[0].endswith("why didn't you just send it")
