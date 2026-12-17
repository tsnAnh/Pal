"""A detached fork (plugin fork, background review, side question) never asks a human.

The fork keeps the calling session's gateway context, so its guards must not post a card to the
chat's notifier or park the session on a pending approval.
"""
import pytest

from agent.turn_facade import bind_detached_fork_origin
from approval import gate as mod

SESSION_KEY = "test-detached-fork-approval"

GATES = {
    "command": lambda: mod.check_all_command_guards("ls", "local"),
    "execute_code": lambda: mod.check_execute_code_guard("import os", "local"),
}


@pytest.mark.parametrize("gate", sorted(GATES))
def test_fork_in_a_gateway_session_never_reaches_the_chats_notifier(gate, monkeypatch):
    mod._gateway_queues.clear()
    mod._gateway_notify_cbs.clear()
    for k in ("HERMES_CRON_SESSION", "HERMES_INTERACTIVE"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("HERMES_GATEWAY_SESSION", "1")
    monkeypatch.setenv("HERMES_SESSION_KEY", SESSION_KEY)
    notified = []
    mod.register_gateway_notify(SESSION_KEY, notified.append)
    try:
        with bind_detached_fork_origin("plugin_fork:sidecheck"):
            GATES[gate]()
    finally:
        mod.unregister_gateway_notify(SESSION_KEY)

    assert notified == [], "the fork's approval reached the chat's notifier"
    assert not mod.has_blocking_approval(SESSION_KEY)
