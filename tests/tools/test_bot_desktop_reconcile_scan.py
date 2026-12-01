"""The gateway's periodic reconcile reads every process's command line only when a screen or a browser
could have been left behind by a launcher that died. A profile that is simply idle costs no process scan."""

from __future__ import annotations

import socket

import psutil
import pytest

from hermes_constants import reset_hermes_home_override, set_hermes_home_override
from tools.bot_desktop import runtime

DEAD_PID = 2 ** 22 + 12345


@pytest.fixture
def idle_state_dir(tmp_path, monkeypatch):
    home = tmp_path / "profile"
    state = home / "bot-desktop"
    (state / "browser-profile" / "Default").mkdir(parents=True)
    monkeypatch.setattr(runtime, "is_supported_host", lambda: True)
    monkeypatch.setattr(runtime, "_X_LOCK_DIR", tmp_path / "xlocks")
    token = set_hermes_home_override(home)
    yield state
    reset_hermes_home_override(token)


@pytest.fixture
def process_scans(monkeypatch):
    scans: list[tuple] = []
    real = psutil.process_iter

    def counting(*args, **kwargs):
        scans.append(args)
        return real(*args, **kwargs)

    monkeypatch.setattr(psutil, "process_iter", counting)
    return scans


def test_reconcile_of_an_idle_profile_scans_no_process(idle_state_dir, process_scans):
    runtime.reconcile()
    assert process_scans == []


def test_reconcile_scans_when_a_dead_launcher_left_its_files(idle_state_dir, process_scans):
    (idle_state_dir / "launcher.pid").write_text(f"{DEAD_PID} 1.0", encoding="utf-8")
    runtime.reconcile()
    assert process_scans


@pytest.mark.platforms("posix")
def test_reconcile_scans_when_a_browser_lock_is_left_on_the_copy(idle_state_dir, process_scans):
    (idle_state_dir / "browser-profile" / "SingletonLock").symlink_to(f"{socket.gethostname()}-{DEAD_PID}")
    runtime.reconcile()
    assert process_scans
