"""A push rejection that blames the APNs setup (wrong key environment, topic or credentials) is recorded durably,
stops the sends that can only be rejected again, is announced to the owner once, and clears itself when the setup
changes or Apple accepts a push. Observed at the APNs HTTP boundary (``httpx.MockTransport``)."""
import asyncio
import time
from types import SimpleNamespace

import pytest

from gateway import device_registry, push_health, push_health_notices, push_notify
from gateway.config import HomeChannel, Platform, PlatformConfig
from tests.waiting import async_wait_until
from tests.gateway.devices_harness import (
    APNS_TOKEN, TOPIC, call, configure_apns, drain_push, install_apns_stub, make_authority, new_apns_stub,
    write_profile_config,
)
from tests.gateway.test_push_notifications import ENABLED, REPLY, answer, finish_turn, phone_with_push

CONFIG_REJECTIONS = [
    (403, "BadEnvironmentKeyInToken", "production"),
    (400, "TopicDisallowed", "sandbox"),
    (403, "InvalidProviderToken", "sandbox"),
    (400, "BadTopic", "production"),
]


@pytest.fixture
def stub(monkeypatch):
    stub = new_apns_stub()
    install_apns_stub(monkeypatch, stub)
    yield stub
    drain_push()


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    return tmp_path


async def backgrounded_phone(root, stub, responses, *, environment="sandbox"):
    write_profile_config(root, ENABLED)
    configure_apns(root, stub)
    stub.responses = responses
    authority = await make_authority(root, answer=answer)
    phone = await phone_with_push(authority, environment=environment)
    await call(phone, "client.attention", {"state": "background"}, rid=5)
    return authority, phone


@pytest.mark.asyncio
@pytest.mark.parametrize("status, reason, environment", CONFIG_REJECTIONS)
async def test_a_rejection_that_blames_the_apns_setup_stops_further_sends_and_tells_the_owner_once(
        root, stub, monkeypatch, status, reason, environment):
    heard = []
    monkeypatch.setattr(push_notify, "_health_listener", lambda authority, error: heard.append(error), raising=False)
    authority, phone = await backgrounded_phone(root, stub, [(status, {"reason": reason})], environment=environment)

    await finish_turn(authority, phone, "turn-1")
    await finish_turn(authority, phone, "turn-2")

    assert len(stub.requests) == 1
    [recorded] = device_registry.push_config_errors(root)
    assert (recorded.environment, recorded.topic, recorded.reason) == (environment, TOPIC, reason)
    assert [(error.reason, error.environment) for error in heard] == [(reason, environment)]
    assert device_registry.push_targets(root)[0].token == APNS_TOKEN
    await phone.close()


@pytest.mark.asyncio
async def test_a_changed_apns_configuration_is_tried_again_and_a_delivery_clears_the_error(root, stub):
    authority, phone = await backgrounded_phone(
        root, stub, [(400, {"reason": "TopicDisallowed"}), (200, {})])
    await finish_turn(authority, phone, "turn-1")
    assert len(device_registry.push_config_errors(root)) == 1

    config = root / "config.yaml"
    config.write_text(config.read_text(encoding="utf-8").replace(TOPIC, "dev.example.allowed"), encoding="utf-8")
    await finish_turn(authority, phone, "turn-2")

    assert [request.headers["apns-topic"] for request in stub.requests] == [TOPIC, "dev.example.allowed"]
    assert device_registry.push_config_errors(root) == []
    await phone.close()


@pytest.mark.asyncio
async def test_a_held_route_is_probed_after_the_retry_window_and_a_delivery_clears_it(root, stub):
    authority, phone = await backgrounded_phone(
        root, stub, [(403, {"reason": "BadEnvironmentKeyInToken"}), (200, {})], environment="production")
    await finish_turn(authority, phone, "turn-1")
    assert len(stub.requests) == 1

    later = time.time() + 2 * push_health.CONFIG_RETRY_SECONDS
    notice = push_notify.Notice(push_notify.Kind.FINISHED, "s", "s:turn:fixed-on-apples-side", REPLY)
    sent = await asyncio.to_thread(push_notify.deliver, authority, notice, later)

    assert sent == 1 and len(stub.requests) == 2
    assert device_registry.push_config_errors(root) == []
    await phone.close()


@pytest.mark.asyncio
async def test_a_dead_token_is_not_mistaken_for_a_configuration_error(root, stub):
    authority, phone = await backgrounded_phone(root, stub, [(400, {"reason": "BadDeviceToken"})])
    await finish_turn(authority, phone)
    assert device_registry.push_targets(root) == []
    assert device_registry.push_config_errors(root) == []
    await phone.close()


def runner_with_home_channel(delivered):
    async def send_home(platform, home, transport, message, failure_fmt):
        delivered.append(message)
        return True

    channel = HomeChannel(platform=Platform.TELEGRAM, chat_id="HOME", name="home")
    return SimpleNamespace(
        _served_profile_homes={}, _send_home_channel_message=send_home,
        _served_home_channel_transports=lambda: [(None, Platform.TELEGRAM, PlatformConfig(), channel, None)])


def a_rejection(**fields):
    values = dict(environment="production", topic=TOPIC, reason="BadEnvironmentKeyInToken", fingerprint="f",
                  first_at=1.0, last_at=1.0, rejections=1)
    return device_registry.PushConfigError(**{**values, **fields})


@pytest.mark.asyncio
async def test_the_owner_hears_about_the_error_on_the_home_channel_of_the_profile_that_owns_the_push(
        root, tmp_path_factory, monkeypatch):
    monkeypatch.setattr("hermes_constants.get_routing_process_hermes_home", lambda: root)
    delivered = []
    runner = runner_with_home_channel(delivered)

    await push_health_notices.send_push_health_notice(
        runner, str(tmp_path_factory.mktemp("another-profile")), a_rejection())
    assert delivered == []

    await push_health_notices.send_push_health_notice(runner, str(root), a_rejection())
    assert len(delivered) == 1
    assert "APNs key is Sandbox-only; Production devices can't receive push." in delivered[0]
    assert "Sandbox & Production access" in delivered[0]


@pytest.mark.asyncio
async def test_an_error_found_on_the_push_thread_reaches_the_home_channel_through_the_gateway_loop(root, monkeypatch):
    monkeypatch.setattr("hermes_constants.get_routing_process_hermes_home", lambda: root)
    monkeypatch.setattr(push_notify, "_health_listener", None, raising=False)
    delivered = []
    push_health_notices.install_push_health_notices(runner_with_home_channel(delivered), asyncio.get_running_loop())

    await asyncio.to_thread(push_notify._health_listener, SimpleNamespace(profile_id=str(root)), a_rejection())

    await async_wait_until(lambda: delivered, what="the owner notice")
    assert len(delivered) == 1
