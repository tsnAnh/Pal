from __future__ import annotations

import asyncio
import json
import socket
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
import uvicorn

import hermes_yaml as yaml
from tests.waiting import wait_until
from tools.mcp.models import get_runtime_store

PING = "mcp__t3code__ping"
SECRET = "Bearer fixture-secret-token"


class ToggleServer:
    def __init__(self):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self.port = probe.getsockname()[1]
        self.url = f"http://127.0.0.1:{self.port}/mcp"
        self._uvicorn = None
        self._thread = None
        self._listener = None

    def start(self):
        from mcp.server import MCPServer

        server = MCPServer("t3code")

        @server.tool()
        def ping() -> str:
            return "pong"

        listener = self._listener = socket.socket()
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", self.port))
        self._uvicorn = uvicorn.Server(uvicorn.Config(
            server.streamable_http_app(host="127.0.0.1"), log_level="critical", lifespan="on",
            timeout_graceful_shutdown=1))
        running = self._uvicorn
        self._thread = threading.Thread(
            target=lambda: asyncio.run(running.serve(sockets=[listener])), daemon=True)
        self._thread.start()
        wait_until(lambda: running.started, what="MCP server started")

    def stop(self):
        if self._uvicorn is None:
            return
        self._uvicorn.should_exit = True
        self._thread.join(timeout=10)
        self._listener.close()
        self._uvicorn = None


@pytest.fixture
def world(tmp_path, monkeypatch):
    import tools.mcp.connection as core
    import tools.mcp.models as _mcp_models
    from tools.mcp.runtime import shutdown_mcp_servers

    root = tmp_path / ".hermes"
    homes = {name: root / "profiles" / name for name in ("chief", "titox")}
    for home in homes.values():
        home.mkdir(parents=True)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("HERMES_HOME", str(root))
    monkeypatch.setenv("NO_PROXY", "*")
    monkeypatch.setattr("agent.secret_scope._MULTIPLEX_ACTIVE", True)
    monkeypatch.setattr("tools.mcp.connection._KEEPALIVE_RPC_TIMEOUT", 1.0)
    for name, value in (("_MAX_BACKOFF_SECONDS", 0.05), ("_MAX_RECONNECT_RETRIES", 0),
                        ("_MAX_INITIAL_CONNECT_RETRIES", 0), ("_MIN_KEEPALIVE_INTERVAL", 0.1),
                        ("_PARKED_RETRY_INTERVAL", 3600), ("_CONNECT_RETRY_BASE_BACKOFF_SEC", 0.05)):
        monkeypatch.setattr(_mcp_models, name, value)
        if hasattr(core, name):
            monkeypatch.setattr(core, name, value)
    attempts: list[str] = []
    run_http = core.MCPServerTask._run_http

    async def counted(task, config):
        attempts.append(config["url"])
        return await run_http(task, config)

    monkeypatch.setattr(core.MCPServerTask, "_run_http", counted)
    server = ToggleServer()

    def configure(profile, **entry):
        entry = {"url": server.url, "headers": {"Authorization": SECRET}, "keepalive_interval": 0.1,
                 "connect_timeout": 5, **entry}
        (homes[profile] / "config.yaml").write_text(yaml.safe_dump(
            {"tools": {"tool_search": {"enabled": "off"}}, "mcp_servers": {"t3code": entry}}), encoding="utf-8")

    for profile in homes:
        configure(profile)
    yield SimpleNamespace(homes=homes, server=server, attempts=attempts, configure=configure)
    shutdown_mcp_servers()
    server.stop()


def _scope(world, profile):
    from gateway.run import _profile_runtime_scope
    return _profile_runtime_scope(world.homes[profile])


def _discover(world, profile):
    from tools.mcp.manager import discover_mcp_tools
    with _scope(world, profile):
        discover_mcp_tools()


def _new_turn(world, profile, toolsets=("t3code",)):
    from agent.turn_context import _refresh_mcp_tools_between_turns
    from model_tools import get_tool_definitions

    with _scope(world, profile):
        agent = SimpleNamespace(
            tools=get_tool_definitions(enabled_toolsets=list(toolsets), quiet_mode=True),
            enabled_toolsets=list(toolsets), disabled_toolsets=None, platform="telegram",
            _session_db=None, session_id=None)
        agent.valid_tool_names = {tool["function"]["name"] for tool in agent.tools}
        _refresh_mcp_tools_between_turns(agent)
        return PING in agent.valid_tool_names


def _parked(world, profile):
    from tools.mcp.manager import get_mcp_status
    with _scope(world, profile):
        return get_mcp_status()[0]["status"] == "failed"


def _lapse_cooldowns():
    import tools.mcp.connection as core
    with get_runtime_store().lock:
        for key in get_runtime_store().connect_retry_after:
            get_runtime_store().connect_retry_after[key] = time.monotonic()


def _drop(world, profile):
    world.server.stop()
    wait_until(lambda: _parked(world, profile), what="connection parked")


def test_server_unreachable_at_the_first_turn_is_in_a_later_turn(world):
    _discover(world, "titox")
    assert not _new_turn(world, "titox")

    world.server.start()

    wait_until(lambda: _new_turn(world, "titox"), interval=0.1, what="tools in a new turn")


def test_dropped_server_is_back_in_a_later_turn(world):
    world.server.start()
    _discover(world, "titox")
    assert _new_turn(world, "titox")
    _drop(world, "titox")
    assert not _new_turn(world, "titox")

    world.server.start()

    wait_until(lambda: _new_turn(world, "titox"), interval=0.1, what="tools in a new turn")


def test_borrowed_connection_that_revives_serves_the_borrowing_profile_again(world):
    import tools.mcp.connection as core

    world.server.start()
    _discover(world, "chief")
    _discover(world, "titox")
    assert _new_turn(world, "chief") and _new_turn(world, "titox")
    assert len(get_runtime_store().servers) == 1
    _drop(world, "chief")

    world.server.start()
    wait_until(lambda: _new_turn(world, "chief"), interval=0.1, what="owner's tools back")

    assert _new_turn(world, "titox")
    assert len(get_runtime_store().servers) == 1


def test_dead_server_gets_one_attempt_per_capped_cooldown_not_one_per_turn(world, monkeypatch):
    import tools.mcp.models as _mcp_models

    monkeypatch.setattr(_mcp_models, "_CONNECT_RETRY_BASE_BACKOFF_SEC", 30.0)
    _discover(world, "titox")
    for _ in range(3):
        _new_turn(world, "titox")
    assert len(world.attempts) == 1

    with get_runtime_store().lock:
        for key in get_runtime_store().connect_failures:
            get_runtime_store().connect_failures[key] = 20
    _lapse_cooldowns()
    for _ in range(3):
        _new_turn(world, "titox")

    wait_until(lambda: len(world.attempts) == 2, what="one retry after the cooldown")
    assert max(get_runtime_store().connect_retry_after.values()) - time.monotonic() <= 60


@pytest.mark.parametrize("order", [("chief", "titox"), ("titox", "chief")])
def test_one_profiles_failing_server_does_not_shadow_the_others_healthy_one(world, order):
    world.configure("chief", url="http://127.0.0.1:9/mcp")
    world.server.start()
    for profile in order:
        _discover(world, profile)
    _lapse_cooldowns()

    assert _new_turn(world, "titox")
    assert not _new_turn(world, "chief")


def test_revival_with_changed_credentials_does_not_serve_the_borrower_the_owners_account(world):
    import tools.mcp.connection as core

    world.server.start()
    _discover(world, "chief")
    _discover(world, "titox")
    _drop(world, "chief")
    world.configure("chief", headers={"Authorization": "Bearer rotated"})

    world.server.start()
    wait_until(lambda: _new_turn(world, "chief"), interval=0.1, what="owner's tools back")
    wait_until(lambda: _new_turn(world, "titox"), interval=0.1, what="borrower's tools back")

    assert len(get_runtime_store().servers) == 2


def test_turn_does_not_connect_disabled_or_unselected_servers_or_nudge_parked_oauth(world):
    import tools.mcp.connection as core

    world.configure("chief", enabled=False)
    world.server.start()
    assert not _new_turn(world, "chief")
    assert not _new_turn(world, "titox", toolsets=("terminal",))
    assert world.attempts == []

    _discover(world, "titox")
    _drop(world, "titox")
    next(iter(get_runtime_store().servers.values()))._auth_type = "oauth"
    before = len(world.attempts)
    world.server.start()
    _lapse_cooldowns()
    for _ in range(3):
        assert not _new_turn(world, "titox")

    assert len(world.attempts) == before


def test_state_names_a_tool_less_profile_without_connecting_or_printing_secrets(world):
    from tools.mcp.manager import mcp_server_state

    _discover(world, "titox")
    before = len(world.attempts)
    with _scope(world, "titox"):
        state = mcp_server_state()

    [row] = state["servers"]
    assert (row["name"], row["enabled"], row["state"], row["live_session"], row["tools_in_profile"]) == (
        "t3code", True, "parked", False, 0)
    assert row["connect_failures"] == 1 and row["last_error_class"]
    assert state["scope"] == row["connection_scope"] and state["scope"].endswith("titox")
    assert len(world.attempts) == before
    assert "fixture-secret-token" not in json.dumps(state)
