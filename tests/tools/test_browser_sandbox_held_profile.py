"""A sandbox Chromium that holds the bot's profile with no DevTools endpoint must not swallow the browser tool.

The "sandbox" here is this host through a plugin environment's ``exec_prefix``, so the real holder probe, stop
and launch-probe scripts run in a real shell against real processes. The stand-in Chromium keeps Chromium's
singleton rule: a launch on a profile a live instance holds is forwarded to it and exits at once.
"""

import contextlib
import os
import subprocess
import sys
import textwrap
import time

import pytest

pytestmark = pytest.mark.platforms("linux")

_STUB = textwrap.dedent("""\
    #!{python}
    import os, socket, sys, time
    udd = next(a.split("=", 1)[1] for a in sys.argv if a.startswith("--user-data-dir="))
    lock = os.path.join(udd, "SingletonLock")
    os.makedirs(udd, exist_ok=True)
    try:
        os.kill(int(os.readlink(lock).rpartition("-")[2]), 0)
        sys.exit(0)
    except (OSError, ValueError):
        pass
    if os.path.islink(lock):
        os.unlink(lock)
    os.symlink(f"{{socket.gethostname()}}-{{os.getpid()}}", lock)
    if "--no-port" not in sys.argv:
        import socket
        s = socket.socket(); s.bind(("127.0.0.1", 0)); s.listen(8)
        tmp = os.path.join(udd, "DevToolsActivePort.tmp")
        open(tmp, "w").write(f"{{s.getsockname()[1]}}\\n/devtools/browser/stub\\n")
        os.replace(tmp, os.path.join(udd, "DevToolsActivePort"))
    time.sleep(120)
    """)


class _LocalSandbox:
    def exec_prefix(self, *, user=None, interactive=True):
        return ["env"]


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    from browser import session_sandbox as browser_session_sandbox
    from bots.desktop import lease, runtime, sandbox_host
    from terminal_backends import streams

    stub = tmp_path / "chromium"
    stub.write_text(_STUB.format(python=sys.executable), encoding="utf-8")
    stub.chmod(0o755)
    udd = str(tmp_path / "profile")
    env = _LocalSandbox()
    monkeypatch.setattr(browser_session_sandbox, "_launched", {})
    monkeypatch.setattr(browser_session_sandbox, "_confirmed", {})
    monkeypatch.setattr(streams, "forward_port", lambda env, port, user=None: port)
    monkeypatch.setattr(streams, "forward_failures", lambda env, port: 0)
    monkeypatch.setattr(streams, "sandbox_temp_dir", lambda env: str(tmp_path))
    monkeypatch.setattr(runtime, "_sandbox_env", lambda create=False: env)
    monkeypatch.setattr(runtime, "published_env", lambda: {"DISPLAY": ":5"})
    monkeypatch.setattr(sandbox_host, "_user_for", lambda env: None)
    monkeypatch.setattr(sandbox_host, "browser_profile_dir", lambda env: udd)
    monkeypatch.setattr(sandbox_host, "chromium_executable", lambda env: str(stub))
    monkeypatch.setattr(lease, "human_holds", lambda profile_key=None: False)

    def hold_profile_without_endpoint() -> int:
        out = subprocess.run(["bash", "-c", f'{stub} "--user-data-dir={udd}" --no-port >/dev/null 2>&1 & echo $!'],
                             capture_output=True, text=True, check=True).stdout
        deadline = time.monotonic() + 10
        while not os.path.islink(os.path.join(udd, "SingletonLock")) and time.monotonic() < deadline:
            time.sleep(0.05)
        return int(out)

    yield browser_session_sandbox, hold_profile_without_endpoint
    for entry in list(browser_session_sandbox._launched.values()):
        _kill(entry[1])
    with contextlib.suppress(OSError, ValueError):
        _kill(int(os.readlink(os.path.join(udd, "SingletonLock")).rpartition("-")[2]))


def _kill(pid: int) -> None:
    subprocess.run(["kill", "-KILL", str(pid)], check=False, capture_output=True)


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _gone_within(pid: int, seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while _alive(pid) and time.monotonic() < deadline:
        time.sleep(0.1)
    return not _alive(pid)


def test_a_chromium_holding_the_profile_without_an_endpoint_is_closed_and_the_browser_comes_up(sandbox):
    sbx, hold = sandbox
    holder = hold()
    info = sbx.create_sandbox_session("cache-key")
    assert info["cdp_url"].endswith("/devtools/browser/stub")
    assert _gone_within(holder, 10)


def test_a_person_working_in_the_holding_chromium_keeps_it(sandbox, monkeypatch):
    from bots.desktop import lease
    sbx, hold = sandbox
    holder = hold()
    monkeypatch.setattr(lease, "human_holds", lambda profile_key=None: True)
    with pytest.raises(sbx.SandboxBrowserError, match="person is using the Browser"):
        sbx.create_sandbox_session("cache-key")
    assert _alive(holder)


def test_a_launch_that_exits_at_once_fails_with_why_instead_of_waiting_out_the_deadline(sandbox, monkeypatch):
    sbx, hold = sandbox
    hold()
    monkeypatch.setattr(sbx, "_take_back_profile", lambda env, user, udd: None)
    monkeypatch.setattr(sbx, "_LAUNCH_TIMEOUT_S", 60.0)
    started = time.monotonic()
    with pytest.raises(sbx.SandboxBrowserError, match="closed itself right after it started"):
        sbx.create_sandbox_session("cache-key")
    assert time.monotonic() - started < 20


def test_a_sandbox_browser_failure_never_sends_the_bot_to_reinstall_chromium(monkeypatch):
    from browser.session_sandbox import SandboxBrowserError
    from tools.browser_use_cli import _local_start_failure
    bot_text = _local_start_failure(SandboxBrowserError("Chromium closed itself right after it started."))
    assert "hermes tools" not in bot_text and "computer_use" in bot_text
    assert "hermes tools" in _local_start_failure(RuntimeError("no browser binary"))
