"""Automatic technical diagnostics reach the Pal app only, whatever the display overrides say.

The agent loop, TurnRunner, response shaping and the adapter's real ``_process_message_background``
egress are real; the provider and the chat transports are scripted doubles that capture every
outbound payload. Nothing leaves the process.
"""
import asyncio
import contextlib
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import gateway.run as gateway_run
import hermes_yaml as yaml
import run_agent
from gateway.config import Platform
from gateway.platforms.base import SendResult
from gateway.platforms.event import MessageEvent
from gateway.session import SessionSource
from gateway.session_local import LocalSessionAdapter
from tests.agent import test_empty_response_recovery_persistence as recovery
from tests.gateway.test_gateway_silence_tokens import _runner
from tests.gateway.test_run_progress_topics import ProgressCaptureAdapter
from tests.waiting import async_wait_until

real_loop = recovery.real_loop
ANSWER = "Your meeting is at 3pm."
DIAGNOSTIC = "The model returned only a silence marker"

NON_PAL = [Platform.DISCORD, Platform.SLACK, Platform.WHATSAPP, Platform.API_SERVER, Platform.MATRIX]
OVERRIDES = {
    "profile-defaults": {},
    "profile-explicit-visible": {"display": {
        "suppress_warning_notifications": False,
        "platforms": {p.value: {"suppress_warning_notifications": False} for p in NON_PAL},
    }},
}


class PalCapture(LocalSessionAdapter):
    """The real Pal adapter type; its transport is the event stream, so ``send`` is a recorded no-op."""

    def __init__(self):
        super().__init__(SimpleNamespace(runner=None, sessions={}))
        self.sent = []

    async def send(self, chat_id, content, reply_to=None, metadata=None):
        self.sent.append({"chat_id": chat_id, "content": content, "metadata": metadata})
        return SendResult(success=True, message_id="pal-1")


async def _turn(monkeypatch, tmp_path, real_loop, adapter, platform, overrides, script, *, profile_home=None,
                reply_expected=False):
    ((profile_home or tmp_path) / "config.yaml").write_text(
        yaml.safe_dump({"display": {"tool_progress": "off"}, **overrides}))
    agent = real_loop.agent
    agent.client = MagicMock()
    agent.client.chat.completions.create.side_effect = lambda **_kw: script.pop(0)

    class IsolatedAgent(run_agent.AIAgent):
        def __new__(cls, **kwargs):
            for key, value in kwargs.items():
                if key.endswith("callback"):
                    setattr(agent, key, value)
            return agent

    monkeypatch.setattr(run_agent, "AIAgent", IsolatedAgent)
    runner = _runner(monkeypatch, tmp_path)
    runner.adapters = {platform: adapter}
    runner.config.get_home_channel = lambda _platform: object()
    runner.session_store.get_model_override.return_value = None
    source = SessionSource(platform=platform, chat_id="dm-1", chat_type="dm", user_id="human")
    key = f"agent:main:{platform.value}:dm:dm-1"
    entry = runner.session_store.get_or_create_session.return_value
    entry.session_key, entry.session_id, entry.platform, entry.chat_type = key, real_loop.sid, platform, "dm"
    event = MessageEvent(text="when is my meeting?", source=source, message_id="m1", reply_expected=True)

    async def handle(ev):
        return await runner._handle_message_with_agent(ev, source, key, 1)

    adapter.set_message_handler(handle)
    adapter._active_sessions.pop(key, None)
    if profile_home is None:
        await adapter._process_message_background(event, key)
    else:
        from gateway.run import _async_profile_runtime_scope
        async with _async_profile_runtime_scope(profile_home):
            await adapter._process_message_background(event, key)
    await asyncio.gather(*adapter._background_tasks)
    with contextlib.suppress(AssertionError):
        await async_wait_until(lambda: adapter.sent, timeout=60 if reply_expected else 3, what="the first outbound payload")
    return [call["content"] for call in adapter.sent]


@pytest.mark.asyncio
@pytest.mark.parametrize("profile", OVERRIDES)
@pytest.mark.parametrize("platform", NON_PAL, ids=lambda p: p.value)
async def test_rejected_silence_never_reaches_a_non_pal_adapter(monkeypatch, tmp_path, real_loop, platform, profile):
    adapter = ProgressCaptureAdapter(platform=platform)
    sent = await _turn(monkeypatch, tmp_path, real_loop, adapter, platform, OVERRIDES[profile],
                       [recovery._response("NO_REPLY")])
    assert not any(DIAGNOSTIC in text for text in sent)
    assert not sent, "no replacement warning either"


@pytest.mark.asyncio
@pytest.mark.parametrize("profile", OVERRIDES)
@pytest.mark.parametrize("platform", NON_PAL, ids=lambda p: p.value)
async def test_an_ordinary_reply_still_reaches_a_non_pal_adapter(monkeypatch, tmp_path, real_loop, platform, profile):
    adapter = ProgressCaptureAdapter(platform=platform)
    sent = await _turn(monkeypatch, tmp_path, real_loop, adapter, platform, OVERRIDES[profile],
                       [recovery._response(ANSWER)])
    assert sent == [ANSWER]


@pytest.mark.asyncio
@pytest.mark.parametrize("profile", OVERRIDES)
async def test_the_pal_app_still_sees_the_rejected_silence_diagnostic(monkeypatch, tmp_path, real_loop, profile):
    adapter = PalCapture()
    sent = await _turn(monkeypatch, tmp_path, real_loop, adapter, Platform.LOCAL, OVERRIDES[profile],
                       [recovery._response("NO_REPLY")])
    assert any(DIAGNOSTIC in text for text in sent)


@pytest.mark.asyncio
async def test_a_diagnostic_notice_is_dropped_by_non_pal_adapters_and_kept_by_pal(tmp_path):
    from gateway.warning_notifications import present_notification

    ran = []

    async def present():
        ran.append(1)

    discord, pal = ProgressCaptureAdapter(platform=Platform.DISCORD), PalCapture()
    for adapter, expect in ((discord, False), (None, False), (pal, True)):
        assert await present_notification(present, platform=Platform.LOCAL, adapter=adapter) is expect
        assert await present_notification(present, platform="local", diagnostic=False, adapter=adapter)
    assert len(ran) == 4


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", NON_PAL, ids=lambda p: p.value)
async def test_emit_warning_and_turn_error_stay_off_non_pal_transports(platform):
    adapter = ProgressCaptureAdapter(platform=platform)
    assert await adapter.emit_warning("c", "diag", logical_platform="local") is None
    event = MessageEvent(text="hi", source=SessionSource(platform=platform, chat_id="c", chat_type="dm"))
    await adapter._notify_turn_error(event, RuntimeError("boom"))
    media = await adapter.emit_media_warning("c", "file failed", caption="the chart")
    assert [c["content"] for c in adapter.sent] == ["the chart"]
    assert media.success is False


def test_a_relay_cannot_claim_a_trusted_logical_platform():
    from gateway.relay.adapter import RelayAdapter

    relay = object.__new__(RelayAdapter)
    relay.platform = Platform.RELAY
    relay._platform_by_chat = {"c": "local"}
    relay.descriptor = SimpleNamespace(platform="local")
    assert relay.warning_notifications_enabled("local", chat_id="c", metadata={"_relay_logical_platform": "local"}) is False


def test_the_pal_adapter_alone_is_trusted():
    from gateway.warning_notifications import diagnostic_turn_muted, is_pal_egress

    meta = {"notification_category": "diagnostic"}
    assert is_pal_egress(PalCapture())
    for other in (ProgressCaptureAdapter(platform=Platform.LOCAL), None, SimpleNamespace(platform=Platform.LOCAL)):
        assert not is_pal_egress(other)
        assert diagnostic_turn_muted(meta, "local", adapter=other)
    assert not diagnostic_turn_muted(meta, "local", adapter=PalCapture())
    assert not diagnostic_turn_muted({}, "local", adapter=None)


@pytest.mark.parametrize("adapter, owed", [(None, ""), ("discord", ""), ("pal", "silence")])
def test_crash_replay_follows_the_same_egress_rule(tmp_path, monkeypatch, adapter, owed):
    runner = _runner(monkeypatch, tmp_path)
    runner.adapters = {Platform.LOCAL: PalCapture()} if adapter == "pal" else (
        {Platform.DISCORD: ProgressCaptureAdapter(platform=Platform.DISCORD)} if adapter else {})
    platform = Platform.LOCAL if adapter == "pal" else Platform.DISCORD
    origin = SessionSource(platform=platform, chat_id="c", chat_type="dm", user_id="u")
    history = [{"role": "user", "content": "q"},
               {"role": "assistant", "content": "NO_REPLY", "timestamp": 100.0}]
    reply = runner._crash_left_reply(history, 50.0, origin)
    assert (DIAGNOSTIC in reply) if owed else reply == ""


PROFILES = {
    "default-profile": {},
    "warnings-allowed-profile": {"display": {
        "suppress_warning_notifications": False,
        "platforms": {p.value: {"suppress_warning_notifications": False} for p in (*NON_PAL, Platform.LOCAL)},
    }},
}


@pytest.mark.asyncio
@pytest.mark.parametrize("profile", PROFILES)
@pytest.mark.parametrize("destination", ["pal", "discord", "slack"])
@pytest.mark.parametrize("scenario", ["rejected-silence", "ordinary-reply"])
async def test_two_independently_bound_profiles_share_one_egress_rule(
        monkeypatch, tmp_path, real_loop, profile, destination, scenario):
    from gateway.run import _async_profile_runtime_scope
    from gateway.warning_notifications import effective_user_config

    from hermes_constants import get_default_hermes_root
    homes = {name: get_default_hermes_root() / "profiles" / name for name in PROFILES}
    pal = destination == "pal"
    platform = Platform.LOCAL if pal else Platform(destination)
    adapter = PalCapture() if pal else ProgressCaptureAdapter(platform=platform)
    response = recovery._response("NO_REPLY" if scenario == "rejected-silence" else ANSWER)
    home = homes[profile]
    home.mkdir(parents=True)
    (home / "config.yaml").write_text(yaml.safe_dump(PROFILES[profile]))
    async with _async_profile_runtime_scope(home):
        assert effective_user_config().get("display", {}).get("suppress_warning_notifications", "unset") == (
            PROFILES[profile].get("display", {}).get("suppress_warning_notifications", "unset"))
    sent = await _turn(monkeypatch, tmp_path, real_loop, adapter, platform, PROFILES[profile], [response],
                       profile_home=home, reply_expected=scenario == "ordinary-reply")
    if scenario == "ordinary-reply":
        assert ANSWER in sent and not any(DIAGNOSTIC in text for text in sent)
    elif pal:
        assert any(DIAGNOSTIC in text for text in sent)
    else:
        assert sent == []
