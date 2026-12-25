"""A shared-bot profile's scheduled job reaches a thread of a Discord channel routed to it. The thread's parent is
the one the gateway recorded on the inbound message (real ``SessionStore``), never anything the job says; real route
table, delivery, preflight and authz gate, with only the Discord adapter faked."""

import asyncio
from concurrent.futures import Future
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

import hermes_yaml as yaml
from cron.scheduler import _deliver_result
from cron.scheduler_preflight import _preflight_check_delivery, shared_route_adapters_for_current_home
from gateway.config import GatewayConfig, Platform, PlatformConfig
from gateway.profile_routing import parse_profile_routes
from gateway.session import SessionSource, SessionStore
from hermes_constants import reset_hermes_home_override, set_hermes_home_override

ROUTED = "100000000000000001"
UNROUTED = "100000000000000002"
THREAD = "200000000000000001"
SIBLING = "200000000000000002"
STRANGE = "200000000000000003"
ELSEWHERE = "200000000000000004"
CHANNEL_ROUTE = {"name": "c", "platform": "discord", "chat_id": ROUTED, "profile": "sec"}


class _Discord:
    def __init__(self):
        self.sent = []

    async def send(self, chat_id, content, metadata=None, **_kw):
        self.sent.append((metadata or {}).get("thread_id") or chat_id)
        return SimpleNamespace(success=True, message_id="m1", error=None)


class _Gateway:
    def __init__(self, root):
        self.root = root
        self.home = root / "profiles" / "sec"
        self.home.mkdir(parents=True)
        self.adapter = _Discord()
        self.route(CHANNEL_ROUTE)

    def route(self, *routes):
        self.routes = list(routes)
        (self.root / "config.yaml").write_text(yaml.safe_dump(
            {"gateway": {"multiplex_profiles": True, "profile_routes": self.routes}}), encoding="utf-8")

    def inbound(self, thread_id, parent_id):
        """What the Discord adapter hands the gateway for a message in a thread."""
        store = SessionStore(self.root / "sessions", GatewayConfig(multiplex_profiles=True))
        store.get_or_create_session(SessionSource(
            platform=Platform.DISCORD, chat_id=thread_id, chat_type="thread", thread_id=thread_id,
            parent_chat_id=parent_id, user_id="300", profile="sec"))

    def delivers(self, deliver, **job):
        self.adapter.sent.clear()
        loop = MagicMock()
        loop.is_running.return_value = True

        def run_now(coro, _loop):
            future = Future()
            future.set_result(asyncio.run(coro))
            return future

        async def no_token(*_args, **_kwargs):
            return {"error": "DISCORD_BOT_TOKEN is not set"}

        shared = shared_route_adapters_for_current_home({Platform.DISCORD: self.adapter})
        with patch("gateway.config.load_gateway_config", return_value=_satellite_config()), \
                patch("cron.scheduler.load_config", return_value={"cron": {"wrap_response": False}}), \
                patch("gateway.outbound.send._send_to_platform", no_token), \
                patch("asyncio.run_coroutine_threadsafe", side_effect=run_now):
            error = _deliver_result({"id": "j1", "name": "brief", "deliver": deliver, **job}, "hello",
                                    adapters=shared, loop=loop)
        assert (error is None) is bool(self.adapter.sent), error
        return bool(self.adapter.sent)

    def preflight(self, deliver, **job):
        with patch("gateway.config.load_gateway_config", return_value=_satellite_config()):
            return _preflight_check_delivery({"id": "j1", "name": "brief", "deliver": deliver, **job})

    def send_allowed(self, chat_id, thread_id=None):
        """The gate ``send_message``, ``hermes send`` and the standalone cron fallback go through."""
        from gateway.run import GatewayRunner

        runner = object.__new__(GatewayRunner)
        runner.config = GatewayConfig(multiplex_profiles=True)
        runner.config.profile_routes = parse_profile_routes(self.routes)
        runner.config._runtime_profile_homes = [("default", self.root), ("sec", self.home)]
        runner._primary_profile_name = "default"
        runner._profile_failed_platforms = {}
        runner._profile_bot_platforms = {}
        runner.adapters = {Platform.DISCORD: self.adapter}
        runner._profile_adapters = {"sec": {}}
        return runner._shared_bot_target_allowed(Platform.DISCORD, "sec", chat_id, thread_id)


def _satellite_config():
    config = MagicMock()
    config.platforms = {}
    config.get_home_channel = lambda _p: None
    config.get_connected_platforms = list
    return config


@pytest.fixture
def gateway(tmp_path, monkeypatch):
    root = tmp_path / "root"
    monkeypatch.setenv("HERMES_HOME", str(root))
    built = _Gateway(root)
    token = set_hermes_home_override(str(built.home))
    try:
        yield built
    finally:
        reset_hermes_home_override(token)


@pytest.mark.parametrize("deliver", [
    f"discord:{THREAD}", f"discord:{THREAD}:{THREAD}", f"discord:{ROUTED}:{THREAD}", "origin"])
def test_thread_of_a_routed_channel_delivers(gateway, deliver):
    gateway.inbound(THREAD, ROUTED)
    job = {"origin": {"platform": "discord", "chat_id": THREAD, "thread_id": THREAD}}
    assert gateway.delivers(deliver, **job)
    assert gateway.adapter.sent == [THREAD]
    assert gateway.send_allowed(THREAD, THREAD)
    assert gateway.send_allowed(THREAD)


def test_thread_without_a_routed_recorded_parent_is_refused(gateway):
    gateway.inbound(THREAD, ROUTED)
    gateway.inbound(ELSEWHERE, UNROUTED)
    assert gateway.delivers(f"discord:{THREAD}")
    for target in (f"discord:{ELSEWHERE}", f"discord:{STRANGE}", f"discord:{ROUTED}:{STRANGE}"):
        assert not gateway.delivers(target), target
    assert not gateway.send_allowed(STRANGE, STRANGE)
    assert not gateway.send_allowed(ELSEWHERE, ELSEWHERE)


@pytest.mark.parametrize("pin", [{"thread_id": THREAD}, {"chat_id": THREAD}])
def test_more_specific_route_gives_the_thread_to_another_bot(gateway, pin):
    gateway.route(CHANNEL_ROUTE, {"name": "o", "platform": "discord", "guild_id": "900", "profile": "other", **pin})
    gateway.inbound(THREAD, ROUTED)
    gateway.inbound(SIBLING, ROUTED)
    assert gateway.delivers(f"discord:{SIBLING}")
    assert not gateway.delivers(f"discord:{THREAD}")
    assert not gateway.delivers(f"discord:{ROUTED}:{THREAD}")
    assert not gateway.send_allowed(THREAD, THREAD)


def test_parent_claimed_by_the_job_is_ignored(gateway):
    gateway.inbound(THREAD, ROUTED)
    gateway.inbound(ELSEWHERE, UNROUTED)
    claim = {"origin": {"platform": "discord", "chat_id": ELSEWHERE, "thread_id": ELSEWHERE,
                        "parent_chat_id": ROUTED}}
    assert gateway.delivers(f"discord:{ROUTED}:{THREAD}")
    assert not gateway.delivers("origin", **claim)
    assert not gateway.delivers(f"discord:{ROUTED}:{ELSEWHERE}")


@pytest.mark.parametrize("deliver,expected", [
    (f"discord:{THREAD}", True), (f"discord:{ROUTED}", True), (f"discord:{ELSEWHERE}", False),
    (f"discord:{STRANGE}", False), (f"discord:{UNROUTED}", False), ("origin", False)])
def test_job_check_before_a_run_agrees_with_delivery(gateway, deliver, expected):
    gateway.inbound(THREAD, ROUTED)
    gateway.inbound(ELSEWHERE, UNROUTED)
    job = {"origin": {"platform": "discord", "chat_id": ELSEWHERE, "thread_id": ELSEWHERE}}
    assert gateway.delivers(deliver, **job) is expected
    assert (gateway.preflight(deliver, **job) is None) is expected


def test_route_pinning_the_thread_needs_no_recorded_parent(gateway):
    gateway.route({"name": "p", "platform": "discord", "chat_id": THREAD, "thread_id": THREAD, "profile": "sec"})
    assert gateway.delivers(f"discord:{THREAD}:{THREAD}")
    assert gateway.preflight(f"discord:{THREAD}:{THREAD}") is None
    assert gateway.send_allowed(THREAD, THREAD)
