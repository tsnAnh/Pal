import asyncio
import json
import threading
import time
from dataclasses import dataclass
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

import hermes_yaml as yaml
from agent.conversation_compression import COMPACTION_STATUS
from agent.credits_tracker import AgentNotice
from agent.i18n import t
from gateway.config import GatewayConfig, HomeChannel, Platform, PlatformConfig
from gateway.display_config import resolve_display_setting
from gateway.platforms.base import SendResult
from gateway.platforms.event import MessageEvent, MessageType
from gateway.session import SessionSource
from gateway.session_contract import SessionRef
from tests.gateway.restart_test_helpers import make_restart_runner
from tests.gateway.test_run_progress_topics import ProgressCaptureAdapter, _run_with_agent
from tests.waiting import async_wait_until

EXTERNAL = [Platform.SLACK, Platform.DISCORD, Platform.TELEGRAM]
PROGRAMMATIC = [Platform.API_SERVER, Platform.WEBHOOK, Platform.MSGRAPH_WEBHOOK]


@pytest.fixture(autouse=True)
def home(monkeypatch, tmp_path):
    import gateway.run as gateway_run

    for name in (
        "HERMES_GATEWAY_BUSY_ACK_ENABLED", "HERMES_GATEWAY_BUSY_STEER_ACK_ENABLED",
        "HERMES_BACKGROUND_NOTIFICATIONS", "HERMES_AGENT_NOTIFY_INTERVAL", "HERMES_TOOL_PROGRESS_MODE",
        "HERMES_SESSION_STALL_TIMEOUT", "HERMES_TELEGRAM_FOLLOWUP_GRACE_SECONDS",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    monkeypatch.setenv("HERMES_MANAGED_DIR", str(tmp_path / "managed"))
    monkeypatch.setattr(gateway_run, "_hermes_home", tmp_path)
    return tmp_path


def _configure(home, config):
    (home / "config.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")


def _read_config(home):
    path = home / "config.yaml"
    return (yaml.safe_load(path.read_text(encoding="utf-8")) or {}) if path.exists() else {}


def _platform_display(platform, **settings):
    key = "cli" if platform is Platform.LOCAL else platform.value
    return {"display": {"platforms": {key: settings}}}


def _source(platform, chat_id="C100"):
    return SessionSource(platform=platform, chat_id=chat_id, chat_type="dm", user_id="U1")


def _event(platform, text, message_id=None):
    return MessageEvent(
        text=text, message_type=MessageType.TEXT, source=_source(platform), message_id=message_id or f"m-{text}")


def _sent(adapter):
    return [call["content"] for call in adapter.sent]


def _runner_for(platform, mode="interrupt"):
    adapter = ProgressCaptureAdapter(platform=platform)
    runner, _ = make_restart_runner(adapter)
    runner.adapters = {platform: adapter}
    runner.config = GatewayConfig(platforms={platform: PlatformConfig(enabled=True, token="***")})
    runner.session_store = None
    runner._busy_input_mode = mode
    runner._busy_text_mode = "interrupt"
    return runner, adapter


class _RunningAgent:
    def __init__(self):
        self.interrupts, self.steers, self.redirects = [], [], []
        self.release = asyncio.Event()
        self._active_children = []

    def interrupt(self, text=None):
        self.interrupts.append(text)
        self.release.set()

    def steer(self, text):
        self.steers.append(text)
        return True

    def redirect(self, text):
        self.redirects.append(text)
        return True

    def get_activity_summary(self):
        return {"api_call_count": 2, "max_iterations": 60, "current_tool": "terminal",
                "seconds_since_activity": 0.1}


def _occupy(runner, event, agent=None):
    agent = agent or _RunningAgent()
    key = runner._session_key_for_source(event.source)
    runner._running_agents[key] = agent
    runner._session_state(key).turn.started_ts = time.time() - 5
    return key, agent


async def _converse_while_busy(platform, mode):
    runner, adapter = _runner_for(platform, mode)
    agent = _RunningAgent()
    started = asyncio.Event()
    turns = []

    async def turn(event):
        turns.append(event.text)
        key = runner._session_key_for_source(event.source)
        if event.text == "first":
            runner._running_agents[key] = agent
            runner._session_state(key).turn.started_ts = time.time() - 5
            started.set()
            await agent.release.wait()
            runner._running_agents.pop(key, None)
        return f"reply to {event.text}"

    adapter.set_message_handler(turn)
    adapter.set_busy_session_handler(runner._handle_active_session_busy_message)
    await adapter.handle_message(_event(platform, "first"))
    await asyncio.wait_for(started.wait(), 60)
    await adapter.handle_message(_event(platform, "second"))
    return adapter, agent, turns


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", EXTERNAL)
@pytest.mark.parametrize("mode", ["interrupt", "queue", "steer"])
async def test_busy_followup_reaches_the_agent_and_only_replies_reach_the_chat(home, platform, mode):
    adapter, agent, turns = await _converse_while_busy(platform, mode)

    assert agent.interrupts == (["second"] if mode == "interrupt" else [])
    assert [text.endswith("second") for text in agent.steers] == ([True] if mode == "steer" else [])
    agent.release.set()
    followups = [] if mode == "steer" else ["second"]
    await async_wait_until(
        lambda: len(adapter.sent) >= 1 + len(followups) and not adapter._active_sessions,
        timeout=60, what="every reply delivered and the lane idle")

    assert turns == ["first", *followups]
    assert _sent(adapter) == [f"reply to {text}" for text in ["first", *followups]]
    assert "onboarding" not in _read_config(home)


class _RedirectingAgent(_RunningAgent):
    _supports_active_turn_redirect = True


class _DelegatingAgent(_RunningAgent):
    def __init__(self):
        super().__init__()
        self._active_children = [object()]


@dataclass(frozen=True)
class _BusyNotice:
    mode: str
    keys: tuple[str, ...]
    effects: frozenset[str]
    agent: type = _RunningAgent
    compressing: bool = False
    draining: bool = False
    starting: bool = False
    inline: bool = False

    def text(self, runner):
        values = {"action": runner._status_action_gerund(), "minutes": 15}
        return "".join(t(f"gateway.busy.{key}", **values) for key in self.keys)


def _notice(mode, *keys, effects, **setup):
    return _BusyNotice(mode, keys, frozenset(effects.split()), **setup)


BUSY_NOTICES = {
    "interrupt": _notice("interrupt", "interrupting_head", "interrupting_tail", effects="interrupt queue"),
    "redirect": _notice(
        "interrupt", "redirected_head", "redirected_tail", effects="redirect", agent=_RedirectingAgent),
    "steer": _notice("steer", "steered_head", "steered_tail", effects="steer"),
    "steer-with-subagents": _notice(
        "steer", "steered_subagents_head", "steered_subagents_tail", effects="steer", agent=_DelegatingAgent),
    "queue": _notice("queue", "queued_head", "queued_tail", effects="queue"),
    "demoted-for-subagents": _notice(
        "interrupt", "subagent_working_head", "demoted_tail", effects="queue", agent=_DelegatingAgent),
    "demoted-for-compression": _notice(
        "interrupt", "compressing_head", "demoted_tail", effects="queue", compressing=True),
    "drain-queued": _notice("queue", "drain_queued", effects="queue", draining=True),
    "drain-queued-inline": _notice("queue", "drain_queued", effects="queue", draining=True, inline=True),
    "setup-waiting": _notice("interrupt", "setup_waiting", effects="queue", starting=True, inline=True),
}


async def _follow_up_while_busy(platform, case):
    from gateway.run import _AGENT_PENDING_SENTINEL

    runner, adapter = _runner_for(platform, case.mode)
    event = _event(platform, "second")
    key, agent = _occupy(runner, event, _AGENT_PENDING_SENTINEL if case.starting else case.agent())
    if case.starting:
        runner._session_state(key).turn.started_ts = time.time() - 900
    if case.draining:
        runner._draining = runner._restart_requested = True
    if case.compressing:
        runner.session_store = SimpleNamespace(
            _lock=threading.Lock(), _ensure_loaded_locked=lambda: None,
            _entries={key: SimpleNamespace(session_id="s1")},
            persistence=SimpleNamespace(coordination=SimpleNamespace(
                get_compression_lock_holder=lambda session_id: "compressing")))
    queued = []

    async def running_session_message(incoming):
        reply = await runner._hm_handle_running_session_message(incoming, incoming.source, key)
        queued.append(adapter._pending_messages.pop(key, None))
        return reply

    if case.inline:
        adapter.set_message_handler(running_session_message)
    else:
        adapter.set_busy_session_handler(runner._handle_active_session_busy_message)
        adapter._active_sessions[key] = asyncio.Event()
    await adapter.handle_message(event)
    if case.inline:
        await async_wait_until(lambda: queued and not adapter._active_sessions, timeout=60, what="the lane idle")
    else:
        queued.append(adapter._pending_messages.pop(key, None))

    taken = {name for name, calls in (
        ("interrupt", getattr(agent, "interrupts", [])), ("redirect", getattr(agent, "redirects", [])),
        ("steer", getattr(agent, "steers", [])), ("queue", [item for item in queued if item is event]),
    ) if calls}
    return runner, adapter, taken


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", EXTERNAL)
@pytest.mark.parametrize("case", BUSY_NOTICES.values(), ids=BUSY_NOTICES)
async def test_busy_notice_is_silent_by_default_and_the_action_still_happens(home, platform, case):
    _, adapter, taken = await _follow_up_while_busy(platform, case)

    assert taken == case.effects
    assert _sent(adapter) == []
    assert adapter.edits == []
    assert "onboarding" not in _read_config(home)


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", EXTERNAL)
@pytest.mark.parametrize("scope", ["platform", "global"])
@pytest.mark.parametrize("case", BUSY_NOTICES.values(), ids=BUSY_NOTICES)
async def test_busy_notice_returns_when_turned_on_without_the_first_time_tip(home, platform, scope, case):
    settings = {"busy_ack_enabled": True, "compact_replies": False,
                **({"busy_steer_ack_enabled": True} if case.mode == "steer" else {})}
    _configure(home, _platform_display(platform, **settings) if scope == "platform" else {"display": settings})

    runner, adapter, taken = await _follow_up_while_busy(platform, case)

    assert taken == case.effects
    assert _sent(adapter) == [case.text(runner)]
    assert "onboarding" not in _read_config(home)


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", EXTERNAL)
async def test_platform_busy_ack_override_beats_the_bridged_global_env(home, monkeypatch, platform):
    monkeypatch.setenv("HERMES_GATEWAY_BUSY_ACK_ENABLED", "false")
    config = _platform_display(platform, busy_ack_enabled=True)
    config["display"]["busy_ack_enabled"] = False
    _configure(home, config)
    runner, adapter = _runner_for(platform)
    event = _event(platform, "second")
    key, _ = _occupy(runner, event)

    await runner._handle_active_session_busy_message(event, key)

    assert len(adapter.sent) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", EXTERNAL)
async def test_env_busy_ack_switch_still_works_without_a_platform_override(home, monkeypatch, platform):
    monkeypatch.setenv("HERMES_GATEWAY_BUSY_ACK_ENABLED", "true")
    runner, adapter = _runner_for(platform)
    event = _event(platform, "second")
    key, _ = _occupy(runner, event)

    await runner._handle_active_session_busy_message(event, key)

    assert len(adapter.sent) == 1


@pytest.mark.asyncio
async def test_local_chat_keeps_the_busy_ack_and_the_first_time_tip(home):
    runner, adapter = _runner_for(Platform.LOCAL)
    event = _event(Platform.LOCAL, "second")
    key, agent = _occupy(runner, event)

    await runner._handle_active_session_busy_message(event, key)

    (ack,) = _sent(adapter)
    assert t("gateway.busy.interrupting_head") in ack
    assert "/busy" in ack
    assert _read_config(home)["onboarding"]["seen"]["busy_input_prompt"] is True
    assert agent.interrupts == ["second"]


@pytest.mark.parametrize("surface", [*(p.value for p in PROGRAMMATIC), "cli", "tui", "desktop", "ios", "acp"])
def test_local_and_programmatic_surfaces_keep_their_busy_ack_default(surface):
    assert resolve_display_setting({}, surface, "busy_ack_enabled") is True
    assert resolve_display_setting({}, surface, "busy_steer_ack_enabled") is True


def test_api_server_display_defaults_are_unchanged():
    defaults = {key: resolve_display_setting({}, "api_server", key) for key in (
        "tool_progress", "long_running_notifications", "busy_ack_detail", "interim_assistant_messages")}
    assert defaults == {"tool_progress": "all", "long_running_notifications": True, "busy_ack_detail": True,
                        "interim_assistant_messages": True}


@pytest.mark.parametrize("platform", [*(p.value for p in EXTERNAL), "signal", "whatsapp", "matrix", "relay", "irc"])
def test_external_chat_defaults_are_quiet_and_operator_values_still_win(platform):
    quiet = {"tool_progress": "off", "long_running_notifications": False, "busy_ack_detail": False,
             "busy_ack_enabled": False, "busy_steer_ack_enabled": False, "interim_assistant_messages": False}
    assert {key: resolve_display_setting({}, platform, key) for key in quiet} == quiet
    loud = {"tool_progress": "all", "long_running_notifications": True, "busy_ack_detail": True,
            "busy_ack_enabled": True, "busy_steer_ack_enabled": True, "interim_assistant_messages": True}
    for config in ({"display": loud}, {"display": {"platforms": {platform: loud}}}):
        assert {key: resolve_display_setting(config, platform, key) for key in loud} == loud


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", EXTERNAL)
@pytest.mark.parametrize(("argument", "key", "mode", "behavior"), [
    ("status", "status", "steer", "behavior_steer_short"),
    ("queue", "set", "queue", "behavior_queue_long"),
    ("steer", "set", "steer", "behavior_steer_long"),
    ("interrupt", "set", "interrupt", "behavior_interrupt_long"),
])
async def test_typed_busy_command_still_answers_during_a_turn(home, platform, argument, key, mode, behavior):
    runner, adapter = _runner_for(platform, "steer")
    event = _event(platform, f"/busy {argument}")
    _occupy(runner, event)
    adapter.set_message_handler(runner._handle_message)
    adapter.set_busy_session_handler(runner._handle_active_session_busy_message)
    adapter._active_sessions[runner._session_key_for_source(event.source)] = asyncio.Event()

    await adapter.handle_message(event)
    await async_wait_until(lambda: adapter.sent, timeout=60)

    assert _sent(adapter) == [t(f"gateway.busy.{key}", mode=mode, behavior=t(f"gateway.busy.{behavior}"))]


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", EXTERNAL)
@pytest.mark.parametrize(("mode", "restarting"), [("interrupt", False), ("interrupt", True), ("queue", False)])
async def test_drain_rejection_is_still_sent(home, platform, mode, restarting):
    runner, adapter = _runner_for(platform, mode)
    runner._draining, runner._restart_requested = True, restarting
    event = _event(platform, "second")
    key, _ = _occupy(runner, event)

    await runner._handle_active_session_busy_message(event, key)

    rejected = t("gateway.busy.drain_rejected", action=runner._status_action_gerund())
    assert _sent(adapter) == [rejected]
    assert await runner._hm_handle_running_session_message(event, event.source, key) == rejected
    assert key not in adapter._pending_messages


@pytest.mark.asyncio
async def test_local_chat_keeps_the_stalled_setup_notice(home):
    from gateway.run import _AGENT_PENDING_SENTINEL

    runner, _ = _runner_for(Platform.LOCAL)
    event = _event(Platform.LOCAL, "second")
    key, _ = _occupy(runner, event, _AGENT_PENDING_SENTINEL)
    runner._session_state(key).turn.started_ts = time.time() - 900

    notice = await runner._hm_handle_running_session_message(event, event.source, key)

    assert notice == t("gateway.busy.setup_waiting", minutes=15)


def _paused_authority(platform):
    live = SimpleNamespace(source=_source(platform), pause_notified=False)
    return SimpleNamespace(sessions={"s": live}, profile_id="profile"), live


@pytest.mark.parametrize("platform", EXTERNAL)
@pytest.mark.parametrize("reason", ["runtime_draining", "session_busy"])
def test_transient_pause_notice_is_silent_and_leaves_the_actionable_one_owed(home, platform, reason):
    from gateway.session_ingress import pause_notice

    authority, live = _paused_authority(platform)
    ref = SessionRef("profile", "s")

    assert pause_notice(authority, ref, reason) is None
    assert live.pause_notified is False
    actionable = pause_notice(authority, ref, "unknown_execution")
    assert actionable and "/reset" in actionable
    assert pause_notice(authority, ref, "unknown_execution") is None


@pytest.mark.parametrize(("platform", "config"), [
    (Platform.LOCAL, {}),
    (Platform.SLACK, _platform_display(Platform.SLACK, busy_ack_enabled=True)),
])
def test_transient_pause_notice_is_kept_locally_and_when_turned_on(home, platform, config):
    from gateway.session_ingress import pause_notice

    _configure(home, config)
    authority, live = _paused_authority(platform)

    assert pause_notice(authority, SessionRef("profile", "s"), "runtime_draining")
    assert live.pause_notified is True


def test_transient_pause_notice_reads_the_owning_profiles_config(home, tmp_path):
    from gateway.session_ingress import pause_notice

    owner = tmp_path / "owner-profile"
    owner.mkdir()
    _configure(owner, _platform_display(Platform.SLACK, busy_ack_enabled=True))
    authority, _ = _paused_authority(Platform.SLACK)
    authority.profile_id = str(owner)

    assert pause_notice(authority, SessionRef("profile", "s"), "session_busy")


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", EXTERNAL)
async def test_slash_confirm_card_still_arrives(home, platform):
    runner, adapter = _runner_for(platform)
    cards = []

    async def send_slash_confirm(**card):
        cards.append(card)
        return SendResult(success=True, message_id="card")

    adapter.send_slash_confirm = send_slash_confirm
    reply = await runner._request_slash_confirm(
        event=_event(platform, "/new"), command="new", title="Start over?", message="This clears the chat.",
        handler=AsyncMock())

    assert reply is None
    assert [card["title"] for card in cards] == ["Start over?"]


class _ClarifyingAgent:
    def __init__(self, **kwargs):
        self.tools = []

    def run_conversation(self, message, conversation_history=None, task_id=None):
        reply = self.clarify_callback(
            [{"qid": "q0", "question": "Which branch?", "choices": ["main", "dev"], "multi_select": False}])
        return {"final_response": reply["answers"]["q0"], "messages": [], "api_calls": 1}


class _ClarifyCardAdapter(ProgressCaptureAdapter):
    cards: list = []

    async def send_clarify(self, chat_id, question, choices, clarify_id, session_key, metadata=None):
        from approval.clarify_gateway import resolve_gateway_clarify

        type(self).cards.append(question)
        asyncio.get_running_loop().call_soon(resolve_gateway_clarify, clarify_id, "dev")
        return SendResult(success=True, message_id="card")


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", EXTERNAL)
async def test_clarify_prompt_still_arrives(monkeypatch, home, platform):
    monkeypatch.setattr(_ClarifyCardAdapter, "cards", [])
    adapter, result = await _run_with_agent(
        monkeypatch, home, _ClarifyingAgent, session_id="sess-clarify", platform=platform, chat_id="C100",
        chat_type="dm", thread_id=None, adapter_cls=_ClarifyCardAdapter)

    assert result["final_response"] == "dev"
    (card,) = adapter.cards
    assert card.startswith("Which branch?")
    assert adapter.sent == []


INTERIM = "Let me check the build log first."
FINAL = "The build failed because the disk is full."


class _NarratingAgent:
    def __init__(self, **kwargs):
        self.tools = []
        self.stream_delta_callback = self.interim_assistant_callback = self.tool_progress_callback = None

    def _stream(self, delta):
        if self.stream_delta_callback is None:
            return False
        self.stream_delta_callback(delta)
        return True

    def run_conversation(self, message, conversation_history=None, task_id=None):
        streamed = self._stream(INTERIM)
        if self.interim_assistant_callback:
            self.interim_assistant_callback(INTERIM, already_streamed=streamed)
        self._stream(None)
        for tool in ("terminal", "read_file"):
            if self.tool_progress_callback:
                self.tool_progress_callback("tool.started", tool, tool, {})
                self.tool_progress_callback("tool.completed", tool, None, None, duration=0.1, is_error=False)
        self._stream(FINAL)
        return {"final_response": FINAL, "messages": [], "api_calls": 3}


async def _narrated_turn(monkeypatch, home, platform, config):
    adapter = ProgressCaptureAdapter(platform=platform)

    async def turn(event):
        _, result = await _run_with_agent(
            monkeypatch, home, _NarratingAgent, session_id="sess-narrated", config_data=config, platform=platform,
            chat_id="C100", chat_type="dm", thread_id=None, adapter_cls=lambda platform: adapter)
        return None if result.get("already_sent") else result["final_response"]

    adapter.set_message_handler(turn)
    await adapter._process_message_background(_event(platform, "hello"), f"agent:main:{platform.value}:dm:C100")
    return adapter


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", EXTERNAL)
async def test_a_turn_with_tool_calls_posts_only_the_final_answer_by_default(monkeypatch, home, platform):
    adapter = await _narrated_turn(monkeypatch, home, platform, None)

    assert _sent(adapter) == [FINAL]
    assert adapter.edits == []


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", EXTERNAL)
@pytest.mark.parametrize("config", [
    lambda platform: _platform_display(platform, interim_assistant_messages=True),
    lambda platform: {"display": {"interim_assistant_messages": True}},
], ids=["platform", "global"])
async def test_explicit_interim_messages_restore_the_sentence_between_tools(monkeypatch, home, platform, config):
    adapter = await _narrated_turn(monkeypatch, home, platform, config(platform))

    assert _sent(adapter) == [INTERIM, FINAL]


@pytest.mark.asyncio
async def test_local_chat_keeps_the_sentence_between_tools(monkeypatch, home):
    from gateway.run_turn_runner import TurnRunner

    published = []
    monkeypatch.setattr(
        TurnRunner, "_publish_execution", lambda self, kind, payload: published.append((kind, payload)) or True)

    adapter = await _narrated_turn(monkeypatch, home, Platform.LOCAL, None)

    assert ("message.interim", {"text": INTERIM, "already_streamed": False}) in published
    assert _sent(adapter) == [INTERIM, FINAL]


LIFECYCLE = "Recalling memories"
WARNING = "Disk almost full"
INFO_NOTICE = "Usage heads-up"
ERROR_NOTICE = "Payment method declined"


class _ChattyAgent:
    memory_modes: list = []
    pause = 0.6

    def __init__(self, **kwargs):
        self.tools = []

    def run_conversation(self, message, conversation_history=None, task_id=None):
        type(self).memory_modes.append(self.memory_notifications)
        self.status_callback("lifecycle", LIFECYCLE)
        self.status_callback("warn", WARNING)
        self.status_callback("lifecycle", COMPACTION_STATUS)
        self.notice_callback(AgentNotice(text=INFO_NOTICE, level="info", key="heads-up"))
        self.notice_callback(AgentNotice(text=ERROR_NOTICE, level="error", key="declined"))
        self.tool_progress_callback("subagent.complete", preview="it broke", status="failed", goal="research")
        time.sleep(self.pause)  # health: allow HX013 -- proving no heartbeat needs the interval to elapse
        return {"final_response": "done", "messages": [], "api_calls": 1}


async def _chatty_turn(monkeypatch, home, platform, config):
    monkeypatch.setattr(_ChattyAgent, "memory_modes", [])
    monkeypatch.setenv("HERMES_AGENT_NOTIFY_INTERVAL", "0.2")
    adapter, result = await _run_with_agent(
        monkeypatch, home, _ChattyAgent, session_id="sess-chatty", platform=platform, chat_id="C100",
        chat_type="dm", thread_id=None, config_data=config or {"display": {}})
    assert result["final_response"] == "done"

    def seen():
        return "\n".join([*_sent(adapter), *(edit["content"] for edit in adapter.edits)])

    await async_wait_until(
        lambda: WARNING in seen() and ERROR_NOTICE in seen(), timeout=60, what="the warning and error")
    delivered = seen()
    heartbeat = t("gateway.progress.working_heartbeat", minutes=0, detail="").split("0")[0].strip()
    return {
        "lifecycle": LIFECYCLE in delivered, "warn": WARNING in delivered, "compaction": COMPACTION_STATUS in delivered,
        "info_notice": INFO_NOTICE in delivered, "error_notice": ERROR_NOTICE in delivered,
        "subagent": "research" in delivered, "heartbeat": heartbeat in delivered,
        "memory": _ChattyAgent.memory_modes[0],
    }


QUIET_TURN = {"lifecycle": False, "warn": True, "compaction": False, "info_notice": False, "error_notice": True,
              "subagent": False, "heartbeat": False, "memory": "off"}


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", EXTERNAL)
async def test_turn_chatter_is_off_but_warnings_and_errors_arrive(monkeypatch, home, platform):
    assert await _chatty_turn(monkeypatch, home, platform, None) == QUIET_TURN


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", EXTERNAL)
async def test_compression_progress_opt_in_still_delivers(monkeypatch, home, platform):
    outcome = await _chatty_turn(monkeypatch, home, platform, {"compression": {"progress_notices": True}})

    assert outcome == {**QUIET_TURN, "compaction": True}


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", EXTERNAL)
async def test_long_running_notifications_restores_lifecycle_chatter(monkeypatch, home, platform):
    outcome = await _chatty_turn(
        monkeypatch, home, platform, _platform_display(platform, long_running_notifications=True))

    assert outcome == {"lifecycle": True, "warn": True, "compaction": False, "info_notice": True,
                       "error_notice": True, "subagent": True, "heartbeat": True, "memory": "off"}


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", EXTERNAL)
async def test_explicit_memory_notifications_win(monkeypatch, home, platform):
    outcome = await _chatty_turn(monkeypatch, home, platform, {"display": {"memory_notifications": "verbose"}})

    assert outcome["memory"] == "verbose"


@pytest.mark.parametrize("platform", [*EXTERNAL, Platform.LOCAL])
def test_long_tool_tip_is_never_posted_to_external_chat(home, platform):
    import queue

    from gateway.run_turn_runner import TurnRunner
    from gateway.turn_context import TurnContext

    _configure(home, {"display": {"tool_progress_command": True}})
    ctx = TurnContext(
        source=_source(platform), progress_mode="all", progress_queue=queue.Queue(), user_config={})

    TurnRunner(MagicMock(), ctx)._progress_onboarding_hint({"duration": 10_000})

    local = platform is Platform.LOCAL
    assert ctx.progress_queue.empty() is not local
    assert ("onboarding" in _read_config(home)) is local


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", [*EXTERNAL, Platform.LOCAL])
async def test_suspended_session_notice(home, platform):
    runner, adapter = _runner_for(platform)
    entry = SimpleNamespace(auto_reset_reason="suspended")

    await runner._hmwa_deliver_auto_reset_notice(entry, _source(platform), [])

    assert bool(adapter.sent) is (platform is Platform.LOCAL)
    assert entry.auto_reset_reason is None


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", EXTERNAL)
@pytest.mark.parametrize("enabled", [False, True])
async def test_home_channel_prompt_is_sent_only_when_status_notices_are_on(home, platform, enabled):
    if enabled:
        _configure(home, _platform_display(platform, long_running_notifications=True))
    runner, adapter = _runner_for(platform)

    group = SessionSource(platform=platform, chat_id="C100", chat_type="group", user_id="U1")

    await runner._hmwa_first_contact_notes(group, [], [])

    assert any("sethome" in content for content in _sent(adapter)) is enabled


@pytest.fixture
def exited_process(monkeypatch):
    import terminal_backends.process_registry as process_registry_module

    real_sleep = asyncio.sleep

    def arm(exit_code):
        session = SimpleNamespace(
            output_buffer="build output\n", exited=True, exit_code=exit_code, command="make build", started_at=None)
        pending = [session]
        monkeypatch.setattr(process_registry_module, "process_registry", SimpleNamespace(
            get=lambda session_id: pending.pop(0) if pending else None,
            is_completion_consumed=lambda session_id: False))
        monkeypatch.setattr(asyncio, "sleep", lambda *a, **k: real_sleep(0))

    return arm


async def _watch(platform, *, agent_notify, busy):
    runner = _runner_for(platform)[0]
    adapter = SimpleNamespace(send=AsyncMock(), _active_sessions={})
    runner.adapters = {platform: adapter}
    runner._enqueue_process_completion_notification = AsyncMock(return_value=True)
    key = f"agent:main:{platform.value}:dm:C100"
    if busy:
        adapter._active_sessions[key] = asyncio.Event()
    await runner._watch_process({
        "session_id": "proc", "check_interval": 0, "platform": platform.value, "chat_id": "C100",
        "session_key": key, "notify_on_complete": agent_notify})
    return [call.args[1] for call in adapter.send.await_args_list]


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", EXTERNAL)
@pytest.mark.parametrize(("agent_notify", "busy"), [(True, True), (False, False)])
async def test_failed_background_process_is_still_reported(home, exited_process, platform, agent_notify, busy):
    exited_process(2)

    (notice,) = await _watch(platform, agent_notify=agent_notify, busy=busy)

    assert "make build" in notice


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", EXTERNAL)
@pytest.mark.parametrize("enabled", [False, True])
async def test_clean_exit_receipt_during_a_busy_turn_is_chatter(home, exited_process, platform, enabled):
    if enabled:
        _configure(home, _platform_display(platform, long_running_notifications=True))
    exited_process(0)

    assert len(await _watch(platform, agent_notify=True, busy=True)) == int(enabled)


def _lifecycle_runner(platform, explicit):
    runner, adapter = _runner_for(platform)
    extra = {} if explicit is None else {"gateway_restart_notification": explicit}
    runner.config = GatewayConfig(platforms={platform: PlatformConfig.from_dict({
        "enabled": True, "token": "***", **extra,
        "home_channel": HomeChannel(platform=platform, chat_id="HOME", name="home").to_dict()})})
    return runner, adapter


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", EXTERNAL)
@pytest.mark.parametrize("explicit", [None, False, True])
async def test_restart_requester_is_answered_unless_turned_off(home, platform, explicit):
    runner, adapter = _lifecycle_runner(platform, explicit)
    (home / ".restart_notify.json").write_text(
        json.dumps({"platform": platform.value, "chat_id": "C100"}), encoding="utf-8")

    await runner._send_restart_notification()

    assert _sent(adapter) == ([] if explicit is False else [t("gateway.startup.restarted")])
    assert not (home / ".restart_notify.json").exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", EXTERNAL)
@pytest.mark.parametrize("explicit", [None, False, True])
async def test_interrupted_cron_job_is_reported_unless_turned_off(home, monkeypatch, platform, explicit):
    runner, adapter = _lifecycle_runner(platform, explicit)
    monkeypatch.setattr("cron.jobs.get_job", lambda job_id: {"id": job_id, "name": "daily-digest"})
    monkeypatch.setattr("cron.scheduler._resolve_delivery_targets", lambda job, for_failure=False: [
        {"platform": platform.value, "chat_id": "C100", "thread_id": None}])

    sent = await runner._notify_interrupted_cron_jobs(["job-1"])

    assert sent == len(adapter.sent) == (0 if explicit is False else 1)


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", EXTERNAL)
@pytest.mark.parametrize("explicit", [None, False, True])
async def test_online_and_restarting_pings_need_an_explicit_opt_in(home, platform, explicit):
    runner, adapter = _lifecycle_runner(platform, explicit)
    _occupy(runner, _event(platform, "working"))

    await runner._notify_active_sessions_of_shutdown()
    await runner._send_home_channel_startup_notifications()

    assert {call["chat_id"] for call in adapter.sent} == ({"C100", "HOME"} if explicit else set())
    assert len(adapter.sent) == (3 if explicit else 0)


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", EXTERNAL)
async def test_in_chat_restart_still_tells_the_requester_whose_turn_is_cut(home, platform):
    runner, adapter = _lifecycle_runner(platform, None)
    event = _event(platform, "working")
    _occupy(runner, event)
    runner._restart_requested, runner._restart_command_source = True, event.source

    await runner._notify_active_sessions_of_shutdown()

    assert [(call["chat_id"], call["content"]) for call in adapter.sent] == [
        ("C100", t("gateway.shutdown.notice_restart"))]


@pytest.mark.asyncio
@pytest.mark.parametrize("explicit", [None, True])
async def test_planned_restart_marker_is_settled_when_no_ping_is_owed(home, explicit):
    runner, adapter = _lifecycle_runner(Platform.SLACK, explicit)
    marker = home / ".restart_pending.json"
    marker.write_text("{}", encoding="utf-8")

    await runner._replay_pending_planned_restart_notification()

    assert len(adapter.sent) == int(bool(explicit))
    assert not marker.exists()


@pytest.mark.parametrize("explicit", [None, False, True])
def test_restart_notification_setting_round_trips(explicit):
    extra = {} if explicit is None else {"gateway_restart_notification": explicit}
    config = PlatformConfig.from_dict({"enabled": True, **extra})

    assert config.gateway_restart_notification is explicit
    assert PlatformConfig.from_dict(config.to_dict()).gateway_restart_notification is explicit


@pytest.mark.parametrize("explicit", [None, False, True])
def test_voice_transcript_echo_defaults_off_on_external_chat(explicit):
    from gateway.run import GatewayRunner

    data = {} if explicit is None else {"stt_echo_transcripts": explicit}
    config = GatewayConfig.from_dict(GatewayConfig.from_dict(data).to_dict())
    runner = object.__new__(GatewayRunner)
    runner.config = config

    echoes = {platform: runner._should_echo_stt_transcripts(platform) for platform in (*EXTERNAL, Platform.LOCAL)}

    assert echoes == {platform: platform is Platform.LOCAL if explicit is None else explicit for platform in echoes}


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", EXTERNAL)
@pytest.mark.parametrize("enabled", [False, True])
async def test_cron_store_recovery_is_chatter_but_the_outage_is_not(home, platform, enabled):
    from cron.store_health import store_key
    from gateway.cron_store_notices import send_cron_store_notice

    if enabled:
        _configure(home, _platform_display(platform, long_running_notifications=True))
    delivered = []
    channel = HomeChannel(platform=platform, chat_id="HOME", name="home")

    async def send_home(target, home_channel, transport, message, failure_fmt):
        delivered.append(message)
        return True

    runner = SimpleNamespace(
        _served_profile_homes={}, _send_home_channel_message=send_home,
        _served_home_channel_transports=lambda: [(None, platform, PlatformConfig(), channel, None)])
    record = SimpleNamespace(store=store_key(home), notice_fields=lambda: {
        "path": "jobs.json", "error": "full", "skipped": 0, "duration": "1m", "jobs": 0})

    await send_cron_store_notice(runner, "unwritable", record)
    await send_cron_store_notice(runner, "recovered", record)

    assert len(delivered) == (2 if enabled else 1)


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", EXTERNAL)
@pytest.mark.parametrize("enabled", [False, True])
async def test_auto_prune_prompt_is_posted_only_when_status_notices_are_on(home, monkeypatch, platform, enabled):
    from gateway.run_housekeeping_disk import maybe_post_auto_prune_prompt
    from hermes_cli import prune_advisor

    if enabled:
        _configure(home, _platform_display(platform, long_running_notifications=True))
    delivered, advised, snoozed = [], [], []
    channel = HomeChannel(platform=platform, chat_id="HOME", name="home")

    async def send_home(target, home_channel, transport, message, failure_fmt):
        delivered.append(message)
        return True

    runner = SimpleNamespace(
        _served_profile_homes={}, _send_home_channel_message=send_home,
        _served_home_channel_transports=lambda: [
            (None, platform, PlatformConfig(), channel, SimpleNamespace(adapter=None))])
    monkeypatch.setattr("hermes_constants.get_routing_process_hermes_home", lambda: home)
    monkeypatch.setattr(prune_advisor, "should_ask", lambda path: object())
    monkeypatch.setattr(prune_advisor, "advise", lambda path: advised.append(path) or object())
    monkeypatch.setattr(prune_advisor, "advice_lines", lambda advice, command_prefix="/": ["Disk is low"])
    monkeypatch.setattr(prune_advisor, "snooze", snoozed.append)

    await asyncio.to_thread(maybe_post_auto_prune_prompt, runner, asyncio.get_running_loop())

    assert [len(delivered), len(advised), len(snoozed)] == [int(enabled)] * 3


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled", [False, True])
async def test_signal_batch_pacing_notice(home, enabled):
    from plugins.platforms.signal.adapter import SignalAdapter

    if enabled:
        _configure(home, _platform_display(Platform.SIGNAL, long_running_notifications=True))
    adapter = object.__new__(SignalAdapter)
    adapter.platform = Platform.SIGNAL
    adapter.send = AsyncMock(return_value=SendResult(success=True))

    await adapter._notify_batch_pacing("group", 2, 3, 120.0)

    assert adapter.send.await_count == int(enabled)


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled", [False, True])
async def test_discord_voice_idle_departure_notice(home, monkeypatch, enabled):
    from plugins.platforms.discord.adapter import DiscordAdapter

    if enabled:
        _configure(home, _platform_display(Platform.DISCORD, long_running_notifications=True))
    channel = SimpleNamespace(send=AsyncMock())
    left = []
    adapter = object.__new__(DiscordAdapter)
    adapter.platform = Platform.DISCORD
    adapter._voice_text_channels = {1: 2}
    adapter._client = SimpleNamespace(get_channel=lambda channel_id: channel)
    adapter._on_voice_disconnect = None
    adapter._voice_mode_getter = None
    adapter.leave_voice_channel = AsyncMock(side_effect=left.append)
    monkeypatch.setattr(asyncio, "sleep", AsyncMock())

    await adapter._voice_timeout_handler(1, 30)

    assert left == [1]
    assert channel.send.await_count == int(enabled)
