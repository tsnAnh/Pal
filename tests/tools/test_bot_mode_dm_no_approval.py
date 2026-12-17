import json

import pytest

from bots import dm_delivery as bot_mode_dm
from tools.message_agent_tool import message_agent_tool
from approval.gate import check_all_command_guards, register_gateway_notify, unregister_gateway_notify
from approval.context import reset_current_session_key, set_current_session_key

# _fresh_probe_cache is the autouse probe-cache reset; importing it applies it here too.
from tests.tools.test_bot_mode_dm import (
    _FakeAgent, _canonical_target, _capture_spawn, _fresh_probe_cache, _managed_home,
)


@pytest.fixture
def delivery_command(tmp_path, monkeypatch):
    calls = _capture_spawn(monkeypatch)
    monkeypatch.setattr(bot_mode_dm, "_dm_dir", lambda: tmp_path)
    home = _managed_home(tmp_path, teammates=("researcher",))
    _canonical_target(monkeypatch, home / "profiles" / "researcher")
    result = json.loads(message_agent_tool(
        target="@researcher", message="status?", agent=_FakeAgent(home, title="Bot Chat")))
    assert result["status"] == "queued"
    return calls[0]["command"]


@pytest.mark.parametrize(
    "client_attached,gateway_turn",
    [(False, False), (True, False), (True, True)],
    ids=["no-client-in-bot-chat", "client-attached-in-bot-chat", "client-attached-in-gateway-bot-chat-turn"])
def test_delivery_runner_command_raises_no_approval_event(delivery_command, client_attached, gateway_turn, monkeypatch):
    events = []
    session_key = "bot-chat-session"
    if gateway_turn:
        monkeypatch.setenv("HERMES_GATEWAY_SESSION", "1")
        monkeypatch.setenv("HERMES_EXEC_ASK", "1")
    token = set_current_session_key(session_key)
    if client_attached:
        register_gateway_notify(session_key, events.append)
    try:
        decision = check_all_command_guards(delivery_command, "local")
    finally:
        unregister_gateway_notify(session_key)
        reset_current_session_key(token)

    assert decision["approved"] is True
    assert events == []
