from types import SimpleNamespace

import pytest

from agent.i18n import t
from agent.stream_delivery import StreamDeliveryMixin
from gateway.config import Platform
from tests.gateway import test_external_chat_quiet as quiet
from tests.gateway.test_run_progress_topics import ProgressCaptureAdapter, _run_with_agent
from tests.waiting import async_wait_until
from tools import delegate_tool_registry as registry

_event, _platform_display, _sent, home = quiet._event, quiet._platform_display, quiet._sent, quiet.home
PLATFORM = Platform.TELEGRAM
SESSION = "sess-bg"
NARRATION = "Enough. Next, iOS Native."
START = "Started 2 background subagents."
RESULT = "Both subagents finished: all green."
INTERIM_ON = _platform_display(PLATFORM, interim_assistant_messages=True)
HEARTBEAT_ON = _platform_display(PLATFORM, long_running_notifications=True)


@pytest.fixture(autouse=True)
def _registry_clean():
    yield
    with registry._active_subagents_lock:
        registry._active_subagents.clear()


def _background_child(owner_session, subagent_id="sa-1", unit_id="unit-1"):
    registry._register_subagent({
        "subagent_id": subagent_id, "goal": "g", "status": "running", "owner_agent_session_id": owner_session,
        "agent": SimpleNamespace(_delegation_unit_id=unit_id),
    })


def _drop_child(subagent_id="sa-1"):
    registry._unregister_subagent(subagent_id)


class _Agent(StreamDeliveryMixin):
    last = None

    def __init__(self, **kwargs):
        self.tools = []
        self.session_id = kwargs.get("session_id")
        self.interim_assistant_callback = kwargs.get("interim_assistant_callback")
        type(self).last = self

    def narrate(self, text):
        self._deliver_interim(text, already_streamed=False, record=[text])


def _heartbeat_agent(owner):
    class Agent(_Agent):
        def run_conversation(self, message, conversation_history=None, task_id=None, **kwargs):
            import time
            if owner:
                _background_child(owner)
            time.sleep(0.6)  # health: allow HX013 -- the heartbeat interval must elapse
            return {"final_response": "done", "messages": [], "api_calls": 1}
    return Agent


@pytest.mark.parametrize("owner,expected", [(SESSION, False), (None, True), ("another-session", True)],
                         ids=["own-child-live", "no-background", "other-sessions-child"])
def test_long_running_notification_waits_for_no_background_work(owner, expected):
    from gateway.run import GatewayRunner

    runner = object.__new__(GatewayRunner)
    runner._running_agents = {}
    agent = SimpleNamespace(session_id=SESSION)
    runner._running_agents["sess"] = agent
    if owner:
        _background_child(owner)

    assert runner._should_emit_long_running_notification("sess", agent, executor_task=None) is expected


@pytest.mark.asyncio
@pytest.mark.parametrize("owner,expected", [(SESSION, False), (None, True)], ids=["background-live", "foreground"])
async def test_still_working_heartbeat_follows_background_work(monkeypatch, home, owner, expected):
    monkeypatch.setenv("HERMES_AGENT_NOTIFY_INTERVAL", "0.2")
    adapter, result = await _run_with_agent(
        monkeypatch, home, _heartbeat_agent(owner), session_id=SESSION, platform=PLATFORM, chat_id="C100",
        chat_type="dm", thread_id=None, config_data=HEARTBEAT_ON)
    assert result["final_response"] == "done"
    heartbeat = t("gateway.progress.working_heartbeat", minutes=0, detail="").split("0")[0].strip()

    delivered = "\n".join([*_sent(adapter), *(edit["content"] for edit in adapter.edits)])

    assert (heartbeat in delivered) is expected


@pytest.mark.asyncio
@pytest.mark.parametrize("background,expected", [(True, [RESULT]), (False, [NARRATION, RESULT])],
                         ids=["background-live", "foreground"])
async def test_commentary_is_dropped_only_while_background_work_runs(monkeypatch, home, background, expected):
    class Agent(_Agent):
        def run_conversation(self, message, conversation_history=None, task_id=None, **kwargs):
            if background:
                _background_child(SESSION)
            self.narrate(NARRATION)
            return {"final_response": RESULT, "messages": [], "api_calls": 1}

    adapter = ProgressCaptureAdapter(platform=PLATFORM)

    async def turn(event):
        _, result = await _run_with_agent(
            monkeypatch, home, Agent, session_id=SESSION, config_data=INTERIM_ON, platform=PLATFORM,
            chat_id="C100", chat_type="dm", thread_id=None, adapter_cls=lambda platform: adapter)
        return None if result.get("already_sent") else result["final_response"]

    adapter.set_message_handler(turn)
    await adapter._process_message_background(_event(PLATFORM, "go"), f"agent:main:{PLATFORM.value}:dm:C100")

    assert _sent(adapter) == expected
    assert Agent.last._interim_text_was_delivered(NARRATION) is not background


@pytest.mark.asyncio
async def test_long_task_posts_one_start_line_and_one_result(monkeypatch, home):
    turns = []

    class Agent(_Agent):
        def run_conversation(self, message, conversation_history=None, task_id=None, **kwargs):
            turns.append(message)
            if len(turns) == 1:
                _background_child(SESSION, "sa-1", "unit-1")
                _background_child(SESSION, "sa-2", "unit-1")
                self.narrate("Spawning the browser check.")
                return {"final_response": START, "messages": [], "api_calls": 1}
            self.narrate("Sibling still running.")
            _drop_child("sa-2")
            return {"final_response": RESULT, "messages": [], "api_calls": 1}

    adapter = ProgressCaptureAdapter(platform=PLATFORM)

    async def turn(event):
        if event.text == "completion":
            _drop_child("sa-1")
        _, result = await _run_with_agent(
            monkeypatch, home, Agent, session_id=SESSION, config_data=INTERIM_ON, platform=PLATFORM,
            chat_id="C100", chat_type="dm", thread_id=None, adapter_cls=lambda platform: adapter)
        return None if result.get("already_sent") else result["final_response"]

    adapter.set_message_handler(turn)
    session_key = f"agent:main:{PLATFORM.value}:dm:C100"
    await adapter._process_message_background(_event(PLATFORM, "long task"), session_key)
    await adapter._process_message_background(_event(PLATFORM, "completion"), session_key)
    await async_wait_until(lambda: len(_sent(adapter)) >= 2, timeout=30, what="start line and result")

    assert len(turns) == 2
    assert _sent(adapter) == [START, RESULT]
