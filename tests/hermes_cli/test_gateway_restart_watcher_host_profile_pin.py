"""A host gateway respawned by the restart watcher must stay the host under a sticky named profile.

``hermes update`` relaunches the multiplex host through the detached restart watcher. The respawn
carries no supervisor marker, so a selector-less ``gateway run`` follows the sticky ``active_profile``
(#22502): after ``hermes profile use <named>`` it re-homed into that profile and was refused ("Profile
'<named>' does not get a gateway of its own"). The update reported the restart as done and the host
stayed down (#132645).
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from hermes_cli import gateway

_HOST_ARGV = [sys.executable, "-m", "hermes_cli.main", "gateway", "run", "--replace"]
_OLD_PID = 4242


@pytest.fixture
def sticky_named_profile(tmp_path, monkeypatch):
    """``active_profile`` names ``worker``; the updater runs on that profile's home, unsupervised."""
    root = tmp_path / ".hermes"
    worker = root / "profiles" / "worker"
    worker.mkdir(parents=True)
    (worker / "config.yaml").write_text("{}\n", encoding="utf-8")
    (root / "active_profile").write_text("worker", encoding="utf-8")
    monkeypatch.setattr("hermes_constants._get_platform_default_hermes_home", lambda: root)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("HERMES_HOME", str(worker))
    for var in ("HERMES_SUPERVISED_CHILD", "HERMES_S6_SUPERVISED_CHILD", "INVOCATION_ID",
                "HERMES_GATEWAY_EXTERNAL_SUPERVISOR"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr("agent.secret_scope.is_multiplex_active", lambda: False)
    return root


class _HostRecord:
    """The host's published rendezvous record; it disappears when the host dies."""

    def __init__(self, monkeypatch, profiles: tuple[str, ...], pid: int = _OLD_PID):
        from gateway import host_rendezvous as hr

        self.alive = True
        record = type("Record", (), {"profiles": profiles, "pid": pid})()
        monkeypatch.setattr(hr, "read_record", lambda role, **_kw: record if self.alive else None)
        monkeypatch.setattr(hr, "record_names_live_owner", lambda _record: self.alive)


def _capture_spawns(monkeypatch, envs: list | None = None) -> list[list[str]]:
    spawned: list[list[str]] = []

    def popen(argv, *a, **kw):
        spawned.append(list(argv))
        if envs is not None:
            envs.append(dict(kw.get("env") or {}))
        return object()

    monkeypatch.setattr(subprocess, "Popen", popen)
    return spawned


def _respawned_home(monkeypatch, root: Path, watcher_argv: list[str], env_home: str | None = None) -> Path:
    """Run the CLI profile pre-parse on the argv the watcher will respawn, in the respawn's env
    (``env_home``: the watcher env's ``HERMES_HOME``; the host's default root when omitted)."""
    respawn = watcher_argv[watcher_argv.index(str(_OLD_PID)) + 1:]
    monkeypatch.setenv("HERMES_HOME", env_home or str(root))  # host_gateway_child_env targets the default root
    monkeypatch.setattr(sys, "argv", ["hermes", *respawn[respawn.index("hermes_cli.main") + 1:]])
    from hermes_cli.main import _apply_profile_override

    _apply_profile_override()
    return Path(os.environ["HERMES_HOME"]).resolve()


def test_live_single_profile_host_respawns_on_the_default_root(sticky_named_profile, monkeypatch):
    """Profile-derived / fleet path: identity inferred while the host is live (``host=None``)."""
    _HostRecord(monkeypatch, ("default",))
    spawned = _capture_spawns(monkeypatch)

    assert gateway.launch_detached_gateway_restart_by_cmdline(_OLD_PID, list(_HOST_ARGV))

    assert _respawned_home(monkeypatch, sticky_named_profile, spawned[0]) == sticky_named_profile.resolve()


def test_worker_restart_helper_restarts_the_worker_while_another_host_is_live(sticky_named_profile, monkeypatch):
    """``/restart`` on a standalone worker gateway: another process's live host record is not this
    gateway's identity, so the helper keeps the worker's home and carries no host profile pin."""
    from gateway.run_shutdown import GatewayShutdownMixin
    from terminal_backends.local_env_policy import GATEWAY_PROFILE_PIN_ENV

    worker_home = sticky_named_profile / "profiles" / "worker"
    _HostRecord(monkeypatch, ("default", "other"), pid=os.getpid() + 100)
    monkeypatch.setattr("gateway.config.load_gateway_config",
                        lambda: type("Cfg", (), {"multiplex_profiles": False})())
    helper_env = GatewayShutdownMixin._restart_watcher_env()

    assert GATEWAY_PROFILE_PIN_ENV not in helper_env
    assert Path(helper_env["HERMES_HOME"]).resolve() == worker_home.resolve()


def test_host_restart_helper_restarts_the_host(sticky_named_profile, monkeypatch):
    """``/restart`` on the host: its detached helper runs a selector-less ``gateway restart`` on the root."""
    from gateway.run_shutdown import GatewayShutdownMixin

    monkeypatch.setenv("HERMES_HOME", str(sticky_named_profile))  # the host gateway runs on the root
    helper_env = GatewayShutdownMixin._restart_watcher_env()
    for key in list(os.environ):
        if key not in helper_env:
            monkeypatch.delenv(key)
    for key, value in helper_env.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(sys, "argv", ["hermes", "gateway", "restart"])
    from hermes_cli.main import _apply_profile_override

    _apply_profile_override()
    assert Path(os.environ["HERMES_HOME"]).resolve() == sticky_named_profile.resolve()
