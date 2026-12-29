"""A dashboard read never returns a save that is only partly written: it waits for the rest of it.

Each case stops a real save between two of its writes, sends the read, and looks at what the read answers."""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor

import hermes_yaml as yaml
import pytest
from fastapi.testclient import TestClient

from hermes_cli import web_server
from hermes_cli.web_routers.save_gate import SAVE_GATE, SaveGate
from hermes_constants import get_hermes_home
from tests.waiting import wait_until

_DEADLINE_S = 20

@pytest.fixture
def client(_isolate_hermes_home):
    return TestClient(web_server.app, headers={web_server._SESSION_HEADER_NAME: web_server._SESSION_TOKEN})


@pytest.fixture
def pool():
    pool = ThreadPoolExecutor(4)
    yield pool
    pool.shutdown(wait=False)


@pytest.fixture
def pause(monkeypatch):
    """``pause(module, name, before=n)`` stops the save on its *n*-th call of that function."""
    reached, release = threading.Event(), threading.Event()

    def install(module, name, *, before=1, result=None):
        real, calls = getattr(module, name), []

        def paused(*args, **kwargs):
            calls.append(name)
            if len(calls) == before:
                reached.set()
                assert release.wait(_DEADLINE_S * 2)
            return result if result is not None else real(*args, **kwargs)

        monkeypatch.setattr(module, name, paused)

    install.reached, install.release = reached, release
    yield install
    release.set()


def _read_during(client, pool, pause, monkeypatch, save, path):
    """The answer to a GET of *path* sent while *save* is stopped half-way, and the save's response."""
    at_gate, enter = threading.Event(), SAVE_GATE.read

    def read():
        at_gate.set()
        return enter()

    monkeypatch.setattr(SAVE_GATE, "read", read)
    saving = pool.submit(save)
    assert pause.reached.wait(_DEADLINE_S)
    reading = pool.submit(client.get, path)
    wait_until(lambda: at_gate.is_set() or reading.done(), timeout=_DEADLINE_S, what="the read to answer or wait")
    pause.release.set()
    response = reading.result(_DEADLINE_S)
    assert response.status_code == 200, response.text
    return response.json(), saving.result(_DEADLINE_S)


@pytest.fixture
def telegram_refs(monkeypatch):
    """``telegram_refs(home)``: a config there that refers to both Telegram keys, saved as "old"."""
    def install(home):
        home.mkdir(parents=True, exist_ok=True)
        (home / ".env").write_text("TELEGRAM_BOT_TOKEN=old\nTELEGRAM_ALLOWED_USERS=old\n", encoding="utf-8")
        refs = {"key": "${TELEGRAM_BOT_TOKEN}", "users": "${TELEGRAM_ALLOWED_USERS}", "vault": "${NOTES_VAULT_KEY}"}
        (home / "config.yaml").write_text(
            yaml.safe_dump({"mcp_servers": {"bb": {"command": "bb", "env": refs}}}), encoding="utf-8")

    for name in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_ALLOWED_USERS"):
        monkeypatch.setenv(name, "old")
    return install


@pytest.mark.parametrize("profile", ["", "p1"])
def test_config_values_read_from_env_change_together(client, pool, pause, monkeypatch, telegram_refs, profile):
    from hermes_cli import config
    from hermes_cli.web_routers import messaging
    monkeypatch.setattr(messaging, "_apply_platform_live", lambda *_: {"applied": True})
    token = "123456:" + "a" * 35
    telegram_refs(get_hermes_home() / "profiles" / profile if profile else get_hermes_home())
    query = f"?profile={profile}" if profile else ""
    pause(config, "save_env_value", before=2)
    seen, saved = _read_during(client, pool, pause, monkeypatch, lambda: client.put(
        f"/api/messaging/platforms/telegram{query}",
        json={"env": {"TELEGRAM_BOT_TOKEN": token, "TELEGRAM_ALLOWED_USERS": "42"}}), f"/api/config{query}")
    assert saved.status_code == 200, saved.text
    env = seen["mcp_servers"]["bb"]["env"]
    assert (env["key"], env["users"]) == (token, "42")


def test_a_config_read_keeps_what_the_secret_sources_supplied_without_a_second_pull(client, monkeypatch, telegram_refs):
    from hermes_cli import env_loader
    home, pulls = get_hermes_home() / "profiles" / "p1", []
    telegram_refs(home)
    monkeypatch.setattr(env_loader, "hydrate_profile_secret_sources", lambda home: pulls.append(home) or {})
    monkeypatch.setattr(env_loader, "get_secret_source_record", lambda _home: ({"NOTES_VAULT_KEY": "kept"}, frozenset()))
    response = client.get("/api/config?profile=p1")
    assert response.json()["mcp_servers"]["bb"]["env"]["vault"] == "kept"
    assert pulls == [home]  # the scope entry's


def test_an_mcp_server_appears_with_its_token(client, pool, pause, monkeypatch):
    from hermes_cli import mcp_config
    monkeypatch.setenv("MCP_NOTES_API_KEY", "")
    pause(mcp_config, "_save_mcp_server")  # its token is in .env by now
    seen, saved = _read_during(client, pool, pause, monkeypatch, lambda: client.post("/api/mcp/servers", json={
        "name": "notes", "url": "https://example.com/mcp", "auth": "header", "bearer_token": "tok"}), "/api/config")
    assert saved.status_code == 200, saved.text
    assert seen["mcp_servers"]["notes"]["headers"]["Authorization"] == "Bearer tok"


def test_messaging_platform_keys_appear_together(client, pool, pause, monkeypatch):
    from hermes_cli import config
    from hermes_cli.web_routers import messaging
    monkeypatch.setattr(messaging, "_apply_platform_live", lambda *_: {"applied": True})
    keys = {"TELEGRAM_BOT_TOKEN": "123456:" + "a" * 35, "TELEGRAM_ALLOWED_USERS": "42"}
    pause(config, "save_env_value", before=2)
    env, saved = _read_during(client, pool, pause, monkeypatch, lambda: client.put(
        "/api/messaging/platforms/telegram", json={"env": keys, "enabled": True}), "/api/env")
    assert saved.status_code == 200, saved.text
    assert [env[key]["is_set"] for key in keys] == [True, True]


@pytest.mark.parametrize(("method", "body", "left"), [
    ("PUT", {"key": "OPENROUTER_API_KEY", "value": "sk-new-value"}, "sk-new-value"),
    ("DELETE", {"key": "OPENROUTER_API_KEY"}, "")])
def test_a_changed_key_and_its_config_copy_change_together(client, pool, pause, monkeypatch, method, body, left):
    from hermes_cli import credential_lifecycle
    home = get_hermes_home()
    (home / ".env").write_text("OPENROUTER_API_KEY=sk-old-value\n", encoding="utf-8")
    (home / "config.yaml").write_text("auxiliary:\n  vision:\n    api_key: sk-old-value\n", encoding="utf-8")
    pause(credential_lifecycle, "_scrub_config_yaml_mirrors")
    seen, saved = _read_during(
        client, pool, pause, monkeypatch, lambda: client.request(method, "/api/env", json=body), "/api/config")
    assert saved.status_code == 200, saved.text
    assert seen["auxiliary"]["vision"].get("api_key", "") == left


def test_reads_run_together_and_a_save_waits_for_them(pool):
    gate, together, leave = SaveGate(), threading.Barrier(2), threading.Event()
    order = []

    def read():
        with gate.read():
            together.wait(_DEADLINE_S)  # passes only with both reads inside
            assert leave.wait(_DEADLINE_S)
            order.append("read")

    def save():
        with gate.save():
            order.append("save")

    def late_read():
        with gate.read():
            order.append("late read")

    reads = [pool.submit(read) for _ in range(2)]
    wait_until(lambda: gate._reads == 2, timeout=_DEADLINE_S)
    saving = pool.submit(save)
    wait_until(lambda: gate._saving, timeout=_DEADLINE_S, what="the save to queue")
    late = pool.submit(late_read)
    leave.set()
    for future in (*reads, saving, late):
        future.result(_DEADLINE_S)
    assert order == ["read", "read", "save", "late read"]


def test_a_save_that_fails_lets_reads_through(pool):
    gate = SaveGate()
    with pytest.raises(OSError, match="disk full"), gate.save():
        raise OSError("disk full")

    def read():
        with gate.read():
            return "read"

    assert pool.submit(read).result(_DEADLINE_S) == "read"
