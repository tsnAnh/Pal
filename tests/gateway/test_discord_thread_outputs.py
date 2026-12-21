from __future__ import annotations

import importlib
import sys
import time
import types
from unittest.mock import MagicMock

import hermes_yaml as yaml
import pytest

from agent.i18n import t
from gateway.config import Platform
from gateway.display_config import status_notices_enabled
from gateway.platforms.base import build_session_key
from gateway.platforms.event import MessageEvent, MessageType
from gateway.session import SessionSource
from gateway.warning_notifications import warning_notifications_enabled
from plugins.platforms.discord.adapter_personas import DiscordPersonaMixin
from tests.gateway.test_run_progress_topics import FakeAgent, ProgressCaptureAdapter, _make_runner

PARENT = "100"
LISTED = "101"
OTHER = "200"
ALL_ON = {"tool_progress": True, "interim": True, "status": True, "warnings": True}
ALL_OFF = {"tool_progress": False, "interim": False, "status": False, "warnings": False}
QUIET_DISCORD = {"tool_progress": "off", "interim_assistant_messages": False, "long_running_notifications": False,
                 "busy_ack_enabled": False, "busy_steer_ack_enabled": False, "busy_ack_detail": False,
                 "suppress_warning_notifications": True}
LOUD_DISCORD = {"tool_progress": "all", "interim_assistant_messages": True, "long_running_notifications": True,
                "busy_ack_enabled": True, "busy_steer_ack_enabled": True, "busy_ack_detail": True,
                "suppress_warning_notifications": False}


class InterimAgent:
    def __init__(self, **kwargs):
        self.interim_assistant_callback = kwargs.get("interim_assistant_callback")
        self.tools = []

    def run_conversation(self, message, conversation_history=None, task_id=None, **kwargs):
        if self.interim_assistant_callback is not None:
            self.interim_assistant_callback("first interim")
        return {"final_response": "done", "messages": [], "api_calls": 1}


class ThreadCaptureAdapter(DiscordPersonaMixin, ProgressCaptureAdapter):
    def __init__(self, outputs):
        super().__init__(platform=Platform.DISCORD)
        self.config.extra = {"threads": {LISTED: {"parent_id": PARENT, "outputs": outputs}}}


def source_in(chat_id: str) -> SessionSource:
    thread_id = chat_id if chat_id == LISTED else None
    return SessionSource(platform=Platform.DISCORD, chat_id=chat_id, chat_type="thread" if thread_id else "group",
                         thread_id=thread_id, user_id="42")


@pytest.fixture
def home(monkeypatch, tmp_path):
    gateway_run = importlib.import_module("gateway.run")
    monkeypatch.setattr(gateway_run, "_hermes_home", tmp_path)
    monkeypatch.setattr(gateway_run, "_resolve_runtime_agent_kwargs", lambda: {"api_key": "***"})
    monkeypatch.delenv("HERMES_TOOL_PROGRESS_MODE", raising=False)
    fake_dotenv = types.ModuleType("dotenv")
    fake_dotenv.load_dotenv = lambda *args, **kwargs: None
    monkeypatch.setitem(sys.modules, "dotenv", fake_dotenv)

    def configure(discord_display):
        (tmp_path / "config.yaml").write_text(
            yaml.safe_dump({"display": {"platforms": {"discord": discord_display}}}), encoding="utf-8")
    return configure


async def run_turn(monkeypatch, adapter, agent_cls, chat_id):
    fake_run_agent = types.ModuleType("run_agent")
    fake_run_agent.AIAgent = agent_cls
    monkeypatch.setitem(sys.modules, "run_agent", fake_run_agent)
    runner = _make_runner(adapter)
    source = source_in(chat_id)
    result = await runner._run_agent(
        message="hello", context_prompt="", history=[], source=source, session_id=f"sess-{chat_id}",
        session_key=build_session_key(source))
    return result, [call["content"] for call in adapter.sent]


@pytest.mark.asyncio
async def test_listed_thread_with_tool_progress_on_posts_progress_over_a_quiet_discord_config(monkeypatch, home):
    home(QUIET_DISCORD)
    result, sent = await run_turn(monkeypatch, ThreadCaptureAdapter({**ALL_OFF, "tool_progress": True}), FakeAgent,
                                  LISTED)
    assert result["final_response"] == "done"
    assert any("pwd" in content for content in sent)


@pytest.mark.asyncio
async def test_listed_thread_with_tool_progress_off_posts_no_progress_over_a_loud_discord_config(monkeypatch, home):
    home(LOUD_DISCORD)
    result, sent = await run_turn(monkeypatch, ThreadCaptureAdapter(ALL_OFF), FakeAgent, LISTED)
    assert result["final_response"] == "done"
    assert sent == []


@pytest.mark.asyncio
async def test_unlisted_chat_keeps_the_discord_display_config(monkeypatch, home):
    home(LOUD_DISCORD)
    _, sent = await run_turn(monkeypatch, ThreadCaptureAdapter(ALL_OFF), FakeAgent, OTHER)
    assert any("pwd" in content for content in sent)


@pytest.mark.asyncio
async def test_listed_thread_with_interim_on_posts_interim_messages(monkeypatch, home):
    home(QUIET_DISCORD)
    _, sent = await run_turn(monkeypatch, ThreadCaptureAdapter({**ALL_OFF, "interim": True}), InterimAgent,
                             LISTED)
    assert "first interim" in sent


@pytest.mark.asyncio
async def test_listed_thread_with_interim_off_posts_no_interim_messages(monkeypatch, home):
    home(LOUD_DISCORD)
    _, sent = await run_turn(monkeypatch, ThreadCaptureAdapter(ALL_OFF), InterimAgent, LISTED)
    assert "first interim" not in sent


@pytest.mark.parametrize("status, discord_display", [(True, QUIET_DISCORD), (False, LOUD_DISCORD)])
def test_listed_thread_status_decides_long_running_notices(home, status, discord_display):
    home(discord_display)
    runner = _make_runner(ThreadCaptureAdapter({**ALL_OFF, "status": status}))
    disp = runner._run_agent_display_settings(source_in(LISTED))
    assert status_notices_enabled(disp.user_config, Platform.DISCORD) is status


def test_listed_thread_with_warnings_off_suppresses_warning_notifications(home):
    home(LOUD_DISCORD)
    runner = _make_runner(ThreadCaptureAdapter(ALL_ON | {"warnings": False}))
    assert not warning_notifications_enabled(
        Platform.DISCORD, runner._run_agent_display_settings(source_in(LISTED)).user_config)
    assert warning_notifications_enabled(
        Platform.DISCORD, runner._run_agent_display_settings(source_in(OTHER)).user_config)


async def busy_ack_sent(adapter, chat_id, mode="interrupt") -> bool:
    runner = _make_runner(adapter)
    runner._busy_input_mode = mode
    runner._pending_messages = {}
    runner._draining = False
    runner.pairing_store = MagicMock()
    runner._is_user_authorized = lambda _source: True
    source = source_in(chat_id)
    event = MessageEvent(text="still there?", message_type=MessageType.TEXT, source=source, message_id="m1")
    session_key = build_session_key(source)
    agent = MagicMock()
    agent.get_activity_summary.return_value = {
        "api_call_count": 2, "max_iterations": 60, "current_tool": None, "last_activity_ts": time.time(),
        "last_activity_desc": "api", "seconds_since_activity": 0.1}
    runner._running_agents[session_key] = agent
    runner._session_state(session_key).turn.started_ts = time.time() - 600
    await runner._handle_active_session_busy_message(event, session_key)
    return bool(adapter.sent)


@pytest.mark.asyncio
async def test_listed_thread_with_status_on_gets_busy_acks_over_config_and_env(monkeypatch, home):
    home(QUIET_DISCORD)
    monkeypatch.setenv("HERMES_GATEWAY_BUSY_ACK_ENABLED", "false")
    assert await busy_ack_sent(ThreadCaptureAdapter({**ALL_OFF, "status": True}), LISTED)


@pytest.mark.asyncio
async def test_listed_thread_with_status_on_gets_steer_acks_over_the_steer_env(monkeypatch, home):
    home(QUIET_DISCORD)
    monkeypatch.setenv("HERMES_GATEWAY_BUSY_ACK_ENABLED", "false")
    monkeypatch.setenv("HERMES_GATEWAY_BUSY_STEER_ACK_ENABLED", "false")
    assert await busy_ack_sent(ThreadCaptureAdapter({**ALL_OFF, "status": True}), LISTED, mode="steer")


@pytest.mark.asyncio
async def test_listed_thread_with_status_off_gets_no_busy_ack_over_config_and_env(monkeypatch, home):
    home(LOUD_DISCORD)
    monkeypatch.setenv("HERMES_GATEWAY_BUSY_ACK_ENABLED", "true")
    assert not await busy_ack_sent(ThreadCaptureAdapter(ALL_ON | {"status": False}), LISTED)


@pytest.mark.asyncio
async def test_unlisted_chat_busy_ack_follows_the_discord_config(monkeypatch, home):
    home(LOUD_DISCORD)
    monkeypatch.delenv("HERMES_GATEWAY_BUSY_ACK_ENABLED", raising=False)
    assert await busy_ack_sent(ThreadCaptureAdapter(ALL_OFF), OTHER)


@pytest.mark.asyncio
async def test_listed_thread_with_every_output_off_still_gets_final_and_failure_replies(home):
    home(QUIET_DISCORD)
    adapter = ThreadCaptureAdapter(ALL_OFF)
    failure = t("gateway.errors.generic_failed")
    await adapter.send(LISTED, "done")
    await adapter.send(LISTED, failure)
    assert [call["content"] for call in adapter.sent] == ["done", failure]
