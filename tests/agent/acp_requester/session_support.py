"""Shared helpers for the requester bridge's process, workspace and session tests."""

import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from agent.acp_requester.confinement import SandboxPolicy
from agent.acp_requester.models import AgentKind
from agent.acp_requester.session import AgentLaunch
from agent.acp_requester.workspace import SessionWorkspace

FAKE_AGENT = Path(__file__).with_name("fake_agent.py")
GIT_ENV = {
    "PATH": "/usr/bin:/bin:/opt/homebrew/bin:/usr/local/bin",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_SYSTEM": os.devnull,
}


class PassthroughConfinement:
    def wrap(self, argv, policy: SandboxPolicy):
        return list(argv)


def run_git(cwd: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        cwd=cwd,
        env={**GIT_ENV, "HOME": str(cwd)},
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.strip()


def make_repo(path: Path) -> Path:
    path.mkdir(parents=True)
    run_git(path, "init", "-q", "-b", "main")
    (path / "seed.txt").write_text("seed\n")
    run_git(path, "add", "-A")
    run_git(path, "commit", "-q", "-m", "seed")
    return path


def make_workspace(tmp_path: Path, task_id: str = "task1") -> SessionWorkspace:
    repo = tmp_path / "repo"
    if not repo.exists():
        make_repo(repo)
    root = tmp_path / "root"
    root.mkdir(exist_ok=True)
    return SessionWorkspace.create(repo, "main", root, task_id)


def interpreter_read_paths() -> tuple[Path, ...]:
    prefixes = {sys.prefix, sys.base_prefix, sys.exec_prefix}
    return tuple(Path(p) for p in prefixes) + (
        Path(sys.executable).resolve(),
        FAKE_AGENT,
    )


def fake_launch(mode: str, **env: str) -> AgentLaunch:
    return AgentLaunch(
        AgentKind.OPENCODE,
        (sys.executable, "-I", str(FAKE_AGENT)),
        {"MODE": mode, **env},
        interpreter_read_paths(),
    )


def pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def wait_gone(pid: int, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not pid_alive(pid):
            return True
        time.sleep(0.05)
    return not pid_alive(pid)


class Background:
    def __init__(self, func):
        self.result = None
        self.error = None
        self._thread = threading.Thread(target=self._run, args=(func,), daemon=True)
        self._thread.start()

    def _run(self, func):
        try:
            self.result = func()
        except BaseException as exc:
            self.error = exc

    def join(self, timeout: float = 10.0):
        self._thread.join(timeout)
        assert not self._thread.is_alive(), "background call did not finish"
        return self
