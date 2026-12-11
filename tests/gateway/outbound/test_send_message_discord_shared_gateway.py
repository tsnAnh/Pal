"""A bot that owns no Discord token posts to its routed channels through the running gateway's shared adapter.
The real ``GatewayRunner`` route gate, real ``profile_routes`` and a real control socket; only the adapter is a fake."""

import argparse
import asyncio
import json
import logging
import re
import threading
from types import SimpleNamespace
from unittest.mock import patch

import pytest

import hermes_yaml as yaml
from gateway.config import GatewayConfig, Platform, PlatformConfig
from gateway.control_socket import GatewayControlServer
from gateway.outbound import shared_discord
from gateway.platforms.base import SendResult
from gateway.profile_routing import parse_profile_routes

ROUTED = "1478220337987715274"
ELSEWHERE = "1478220337987715999"
GATEWAY_TOKEN = ".".join(["".join(["MTIzNDU2", "Nzg5MDEy", "MzQ1Njc4"]), "GabcDE", "".join(["abcdefghij", "klmnopqrst", "uvwxyz0123456789"])])


class SharedAdapter:
    def __init__(self):
        self.sent = []
        self.results = []

    async def send(self, chat_id, content, metadata=None, **_kw):
        self.sent.append((chat_id, content, metadata))
        if self.results:
            return self.results.pop(0)
        return SendResult(success=True, message_id=f"m{len(self.sent)}")


@pytest.fixture
def world(tmp_path, monkeypatch):
    from gateway.run import GatewayRunner

    home = tmp_path / "hh"
    (home / "profiles" / "sec").mkdir(parents=True)
    (home / "config.yaml").write_text(yaml.safe_dump({"gateway": {"multiplex_profiles": True, "profile_routes": [
        {"name": "sec-discord", "platform": "discord", "profile": "sec", "chat_id": ROUTED}]}}), encoding="utf-8")
    monkeypatch.setenv("HERMES_HOME", str(home / "profiles" / "sec"))
    runner = object.__new__(GatewayRunner)
    runner.config = GatewayConfig(multiplex_profiles=True)
    runner.config.platforms = {Platform.DISCORD: PlatformConfig(enabled=True, token=GATEWAY_TOKEN)}
    runner.config.profile_routes = parse_profile_routes([
        {"name": "sec-discord", "platform": "discord", "profile": "sec", "chat_id": ROUTED}])
    runner.config._runtime_profile_homes = [("default", home), ("sec", home / "profiles" / "sec")]
    runner._primary_profile_name = "default"
    runner._profile_failed_platforms = {}
    runner._profile_bot_platforms = {}
    adapter = SharedAdapter()
    runner.adapters = {Platform.DISCORD: adapter}
    runner._profile_adapters = {"sec": {}}
    monkeypatch.setattr(shared_discord, "_SEND_ATTEMPTS", 3)
    monkeypatch.setattr(shared_discord, "_RETRY_DELAY_S", 0)
    with patch("hermes_cli.profiles.get_active_profile_name", return_value="sec"):
        yield SimpleNamespace(runner=runner, adapter=adapter, home=home)


def _in_the_gateway(world):
    return patch("gateway.run._gateway_runner_ref", return_value=world.runner)


def _outside_the_gateway():
    return patch("gateway.run._gateway_runner_ref", return_value=None)


@pytest.fixture
def control_socket(world):
    loop = asyncio.new_event_loop()
    thread = threading.Thread(target=loop.run_forever, daemon=True)
    thread.start()
    server = GatewayControlServer(world.home)
    server.private_handlers[shared_discord.VERB] = shared_discord.send_verb(world.runner, loop)
    assert asyncio.run_coroutine_threadsafe(server.start(), loop).result(10)
    yield server
    asyncio.run_coroutine_threadsafe(server.stop(), loop).result(10)
    loop.call_soon_threadsafe(loop.stop)
    thread.join(10)
    loop.close()


def _call_tool(args):
    from gateway.outbound.send import send_message_tool

    profile_config = SimpleNamespace(platforms={}, get_home_channel=lambda _platform: None)
    with patch("gateway.config.load_gateway_config", return_value=profile_config), \
            patch("gateway.outbound.send._authorize_relay_target", return_value=None), \
            patch("tools.interrupt.is_interrupted", return_value=False), \
            patch("model_tools._run_async", side_effect=lambda coro: asyncio.run(coro)), \
            patch("gateway.mirror.mirror_to_session", return_value=False):
        return json.loads(send_message_tool(args))


def test_a_tokenless_profile_sends_to_a_routed_channel_through_the_shared_adapter_in_the_gateway(world):
    with _in_the_gateway(world):
        result = _call_tool({"target": f"discord:{ROUTED}", "message": "good morning"})

    assert result["success"] is True and result["chat_id"] == ROUTED
    assert world.adapter.sent == [(ROUTED, "good morning", None)]


def test_a_thread_the_route_does_not_pin_is_refused(world):
    with _in_the_gateway(world):
        result = _call_tool({"target": f"discord:{ROUTED}:555", "message": "in a thread"})

    assert "error" in result and world.adapter.sent == []


def test_a_channel_no_route_maps_to_the_profile_is_refused_with_a_clear_error(world):
    with _in_the_gateway(world):
        result = _call_tool({"target": f"discord:{ELSEWHERE}", "message": "hello"})

    assert "profile_routes" in result["error"] and ELSEWHERE in result["error"]
    assert world.adapter.sent == []


def test_a_message_over_the_discord_limit_arrives_as_ordered_messages_none_dropped(world):
    text = " ".join(f"w{index:04d}" for index in range(420))[:2500]
    assert len(text) == 2500

    with _in_the_gateway(world):
        result = _call_tool({"target": f"discord:{ROUTED}", "message": text})

    sent = [content for _chat, content, _metadata in world.adapter.sent]
    assert result["success"] is True and len(sent) == 2
    assert all(len(chunk) <= 2000 for chunk in sent)
    assert sent[0].endswith("(1/2)") and sent[1].endswith("(2/2)")
    body = "".join(re.sub(r"\(\d/\d\)$", "", chunk) for chunk in sent)
    assert body.replace(" ", "") == text.replace(" ", "")


def test_a_transient_failure_is_retried_and_a_lasting_one_is_reported_not_swallowed(world, caplog):
    caplog.set_level(logging.WARNING)
    world.adapter.results = [SendResult(success=False, error="send_path_degraded", retryable=True)]
    with _in_the_gateway(world):
        result = _call_tool({"target": f"discord:{ROUTED}", "message": "again"})
    assert result["success"] is True and len(world.adapter.sent) == 2
    assert any("retrying" in record.getMessage() for record in caplog.records)

    world.adapter.sent.clear()
    world.adapter.results = [SendResult(success=False, error="send_path_degraded", retryable=True)] * 3
    with _in_the_gateway(world):
        result = _call_tool({"target": f"discord:{ROUTED}", "message": "again"})
    assert "send_path_degraded" in result["error"] and len(world.adapter.sent) == 3


def test_a_refusal_that_is_not_transient_is_not_retried(world):
    world.adapter.results = [SendResult(success=False, error="Missing Permissions")]
    with _in_the_gateway(world):
        result = _call_tool({"target": f"discord:{ROUTED}", "message": "no"})
    assert "Missing Permissions" in result["error"] and len(world.adapter.sent) == 1


def test_the_cli_reaches_the_shared_adapter_through_the_gateway_control_socket(world, control_socket, capsys):
    from hermes_cli.send_cmd import cmd_send

    args = argparse.Namespace(to=f"discord:{ROUTED}", message="from the cli", file=None, subject=None, mentions=None,
                              list_targets=False, json=True, quiet=False)
    with _outside_the_gateway(), patch("hermes_cli.send_cmd._load_hermes_env"), \
            patch("gateway.config.load_gateway_config",
                  return_value=SimpleNamespace(platforms={}, get_home_channel=lambda _p: None)), \
            patch("gateway.outbound.send._authorize_relay_target", return_value=None), \
            patch("gateway.mirror.mirror_to_session", return_value=False), \
            pytest.raises(SystemExit) as exit_info:
        cmd_send(args)

    assert exit_info.value.code == 0
    assert world.adapter.sent == [(ROUTED, "from the cli", None)]
    assert json.loads(capsys.readouterr().out)["success"] is True


def test_the_gateway_refuses_an_unrouted_channel_for_an_outside_caller(world, control_socket):
    with _outside_the_gateway():
        result = _call_tool({"target": f"discord:{ELSEWHERE}", "message": "hello"})

    assert "profile_routes" in result["error"]
    assert world.adapter.sent == []


def test_a_profile_that_is_not_a_shared_bot_satellite_cannot_borrow_the_bot_through_the_socket(world, control_socket):
    with patch("hermes_cli.profiles.get_active_profile_name", return_value="default"), _outside_the_gateway():
        result = _call_tool({"target": f"discord:{ROUTED}", "message": "hello"})

    assert "error" in result and world.adapter.sent == []


def test_without_a_running_gateway_the_error_says_to_start_it(world):
    with _outside_the_gateway():
        result = _call_tool({"target": f"discord:{ROUTED}", "message": "hello"})

    assert result["error"] == shared_discord.NO_GATEWAY


def test_a_profile_that_owns_a_token_keeps_its_own_standalone_send(world):
    owned = SimpleNamespace(platforms={Platform.DISCORD: PlatformConfig(enabled=True, token="own-token")},
                            get_home_channel=lambda _p: None)
    standalone = []

    async def own_sender(pconfig, chat_id, message, **_kw):
        standalone.append((pconfig.token, chat_id, message))
        return {"success": True, "message_id": "own"}

    from gateway.outbound.send import send_message_tool
    with _in_the_gateway(world), patch("gateway.config.load_gateway_config", return_value=owned), \
            patch("gateway.outbound.send._authorize_relay_target", return_value=None), \
            patch("tools.interrupt.is_interrupted", return_value=False), \
            patch("model_tools._run_async", side_effect=lambda coro: asyncio.run(coro)), \
            patch("gateway.mirror.mirror_to_session", return_value=False), \
            patch("gateway.outbound.send._plugin_standalone_sender", return_value=(own_sender, None)):
        result = json.loads(send_message_tool({"target": f"discord:{ROUTED}", "message": "mine"}))

    assert result["success"] is True and standalone == [("own-token", ROUTED, "mine")]
    assert world.adapter.sent == []


def test_cron_delivery_for_a_tokenless_profile_resolves_and_ends_in_the_same_send(world):
    from cron.scheduler_delivery import _resolve_target_transport
    from gateway.outbound.send import _send_to_platform

    config = SimpleNamespace(platforms={}, get_home_channel=lambda _p: None)
    resolved, error = _resolve_target_transport(
        {"id": "j1"}, Platform.DISCORD, "discord", {"chat_id": ROUTED}, {}, config)
    assert error is None
    pconfig = resolved[1]

    with _in_the_gateway(world):
        result = asyncio.run(_send_to_platform(Platform.DISCORD, pconfig, ROUTED, "daily reminder"))

    assert result["success"] is True
    assert world.adapter.sent == [(ROUTED, "daily reminder", None)]


def test_the_token_never_reaches_the_profile_its_logs_or_its_output(world, control_socket, caplog):
    caplog.set_level(logging.DEBUG)
    world.adapter.results = [SendResult(success=False, error=f"401 Unauthorized {GATEWAY_TOKEN}")]
    asked = []
    from gateway.control_socket import query_gateway_control as real_query

    def spy(home, verb, *, params=None, timeout=2.0):
        asked.append(json.dumps(params))
        return real_query(home, verb, params=params, timeout=timeout)

    with _outside_the_gateway(), patch("gateway.control_socket.query_gateway_control", spy):
        result = _call_tool({"target": f"discord:{ROUTED}", "message": "hello"})

    assert asked and GATEWAY_TOKEN not in "".join(asked)
    assert GATEWAY_TOKEN not in json.dumps(result)
    assert GATEWAY_TOKEN not in caplog.text
    assert "error" in result


def test_an_attachment_is_refused_not_silently_dropped(world, tmp_path):
    picture = tmp_path / "chart.png"
    picture.write_bytes(b"png")
    with _in_the_gateway(world):
        result = _call_tool({"target": f"discord:{ROUTED}", "message": f"look MEDIA:{picture}"})

    assert "attachments" in result["error"] and world.adapter.sent == []


def test_a_profile_with_no_discord_route_keeps_the_not_configured_error(world):
    (world.home / "config.yaml").write_text(yaml.safe_dump({"gateway": {"multiplex_profiles": True}}), encoding="utf-8")
    with _in_the_gateway(world):
        result = _call_tool({"target": f"discord:{ROUTED}", "message": "hello"})

    assert "not configured" in result["error"] and world.adapter.sent == []
