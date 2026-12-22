import json
import shlex
import subprocess
from types import SimpleNamespace

import pytest

from agent import bot_chain
from cron import scheduler
from tests.tools.test_bot_mode_dm import (
    _FakeAgent, _canonical_target, _capture_spawn, _fresh_probe_cache, _managed_home,
)
from bots import dm_delivery as bot_mode_dm
from approval.gate import check_all_command_guards
from tools import message_agent_tool as message_agent
from tools.message_agent_tool import ensure_message_agent_tool

pytest_plugins = ["tests.fixtures.bot_dm_translator"]

JOB = {"id": "9526dbf9cf7c", "name": "Friction sweep"}


@pytest.fixture(autouse=True)
def _fresh_chains():
    bot_chain._CHAINS.clear()
    yield
    bot_chain._CHAINS.clear()


def _cron_agent(home, monkeypatch, job=JOB):
    from run_agent import AIAgent

    monkeypatch.setenv("HERMES_HOME", str(home))
    setup = scheduler._CronAgentSetup(
        model="mock-model", max_iterations=4,
        runtime={"provider": "custom", "base_url": "http://127.0.0.1:9/v1", "api_key": "test-key",
                 "api_mode": "chat_completions"})
    agent = scheduler._construct_cron_agent(AIAgent, job, {}, setup, workdir=None, session_id="cron-session",
                                            session_db=None)
    agent.persistence = SimpleNamespace(scope=SimpleNamespace(profile_dir=home),
                                        sessions=SimpleNamespace(get_title=lambda _sid: ""))
    return agent


def _names(agent):
    return [tool["function"]["name"] for tool in agent.tools or []]


def _send(agent, **kwargs):
    args = {"target": "researcher", "message": "Report the build status.", **kwargs}
    return json.loads(message_agent.message_agent_tool(task_id="cron:9526dbf9cf7c:run", agent=agent, **args))


def test_a_scheduled_run_gains_message_agent_and_no_interactive_tool(tmp_path, monkeypatch):
    home = _managed_home(tmp_path)
    agent = _cron_agent(home, monkeypatch)
    before = _names(agent)

    assert ensure_message_agent_tool(agent) is True
    assert _names(agent) == [*before, "message_agent"]
    assert "message_agent" in agent.valid_tool_names
    assert not {"clarify", "send_message", "cronjob", "device"} & set(agent.valid_tool_names)
    assert ensure_message_agent_tool(agent) is True
    assert _names(agent) == [*before, "message_agent"]


@pytest.mark.parametrize("case", ["unmanaged install", "job emptied its toolsets", "agent the scheduler did not build"])
def test_no_message_agent_where_a_scheduled_run_does_not_allow_it(tmp_path, monkeypatch, case):
    if case == "unmanaged install":
        home = tmp_path / ".hermes"
        home.mkdir()
    else:
        home = _managed_home(tmp_path)
    if case == "agent the scheduler did not build":
        agent = _FakeAgent(home, title="")
        agent.platform = "cron"
    else:
        job = {**JOB, "enabled_toolsets": []} if case == "job emptied its toolsets" else JOB
        agent = _cron_agent(home, monkeypatch, job)
    calls = _capture_spawn(monkeypatch)

    assert ensure_message_agent_tool(agent) is False
    assert "message_agent" not in _names(agent)
    assert "error" in _send(agent)
    assert calls == []


def test_a_scheduled_send_follows_the_chat_rules(tmp_path, monkeypatch, translator):
    home = _managed_home(tmp_path)
    authority = _canonical_target(monkeypatch, home / "profiles" / "researcher")
    monkeypatch.setattr(bot_mode_dm, "_dm_dir", lambda: tmp_path)
    _capture_spawn(monkeypatch)
    agent = _cron_agent(home, monkeypatch)

    assert "No teammate named 'mallory'" in _send(agent, target="mallory")["error"]
    assert authority.calls == []

    assert _send(agent)["status"] == "queued"
    assert "already sent this exact message" in _send(agent)["error"]
    assert len(authority.calls) == 1
    assert authority.calls[0][1]["author"] == {"id": "bot:default", "name": "hermes", "is_bot": True}

    translator.answer = lambda _document: "<translation>Please report the test results.</translation>"
    ack = _send(agent, message="Anh ơi, báo cáo giúp em kết quả kiểm thử.")
    assert ack["status"] == "queued" and "translated" in ack["translation"], ack
    assert "Please report the test results." in authority.calls[1][1]["message"]


def test_the_reply_runner_outlives_the_run_and_never_notifies_it(tmp_path, monkeypatch):
    home = _managed_home(tmp_path)
    _canonical_target(monkeypatch, home / "profiles" / "researcher")
    monkeypatch.setattr(bot_mode_dm, "_dm_dir", lambda: tmp_path)
    calls = _capture_spawn(monkeypatch)

    ack = _send(_cron_agent(home, monkeypatch))

    assert (ack["status"], ack["reply_delivery"]) == ("queued", "bot_chat")
    assert "Bot Chat" in ack["detail"] and "process(action=" not in ack["detail"]
    [call] = calls
    assert call["persist_on_release"] is True and call["notify_on_complete"] is False
    assert "--reply-wake" in shlex.split(call["command"])
    monkeypatch.setenv("HERMES_CRON_SESSION", "1")
    assert check_all_command_guards(call["command"], "local")["approved"] is True


def test_the_reply_runner_of_a_scheduled_send_is_a_script_that_starts(tmp_path, monkeypatch):
    home = _managed_home(tmp_path)
    _canonical_target(monkeypatch, home / "profiles" / "researcher")
    monkeypatch.setattr(bot_mode_dm, "_dm_dir", lambda: tmp_path)
    calls = _capture_spawn(monkeypatch)
    _send(_cron_agent(home, monkeypatch))
    interpreter, script = shlex.split(calls[0]["command"])[:2]
    reply = tmp_path / "reply.json"
    reply.write_text(json.dumps({"reply": "Build is green."}), encoding="utf-8")

    started = subprocess.run([interpreter, script, "--wait-reply", str(reply), "@researcher", "5"],
                             capture_output=True, text=True, timeout=60, check=False)

    assert started.returncode == 0, started.stderr
    assert "Build is green." in started.stdout


def test_a_notify_only_scheduled_send_starts_no_runner(tmp_path, monkeypatch):
    home = _managed_home(tmp_path)
    _canonical_target(monkeypatch, home / "profiles" / "researcher")
    monkeypatch.setattr(bot_mode_dm, "_dm_dir", lambda: tmp_path)
    calls = _capture_spawn(monkeypatch)

    ack = _send(_cron_agent(home, monkeypatch), expects_reply=False)

    assert (ack["status"], ack["expects_reply"]) == ("queued", False)
    assert calls == []


def test_a_scheduled_fan_out_wakes_once(tmp_path, monkeypatch):
    home = _managed_home(tmp_path, teammates=("researcher", "coder"))
    _canonical_target(monkeypatch, home / "profiles" / "researcher", home / "profiles" / "coder")
    monkeypatch.setattr(bot_mode_dm, "_dm_dir", lambda: tmp_path)
    calls = _capture_spawn(monkeypatch)

    ack = _send(_cron_agent(home, monkeypatch), target="researcher,coder")

    assert ack["reply_delivery"] == "bot_chat" and "Bot Chat" in ack["detail"]
    [call] = calls
    assert call["persist_on_release"] is True and "--reply-wake" in shlex.split(call["command"])


def test_a_chat_turn_still_spawns_the_notifying_runner(tmp_path, monkeypatch):
    home = _managed_home(tmp_path)
    _canonical_target(monkeypatch, home / "profiles" / "researcher")
    monkeypatch.setattr(bot_mode_dm, "_dm_dir", lambda: tmp_path)
    calls = _capture_spawn(monkeypatch)

    ack = _send(_FakeAgent(home, title="Bot Chat"))

    assert ack["reply_delivery"] == "notification"
    [call] = calls
    assert call["notify_on_complete"] is True and not call.get("persist_on_release")
    assert "--reply-wake" not in shlex.split(call["command"])
