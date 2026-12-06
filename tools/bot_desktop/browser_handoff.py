"""Give the owner a normal browser and the bot a debuggable browser, on the same profile in turn."""

from __future__ import annotations

import subprocess
from pathlib import Path

import psutil

from agent.deadline import poll_until
from tools import browser_launcher
from tools.bot_desktop import browser, chrome_profile, lease, runtime, x11_browser

_BROWSER_WAIT_S = 8.0
_POLL_S = 0.1


def _profile_browser(user_data_dir: str) -> psutil.Process | None:
    """Resolve Chromium's singleton to a live local process on exactly this profile."""
    if browser_launcher.foreign_holder(user_data_dir) is not None:
        raise RuntimeError("This browser profile is open on another computer. Close it there and try again.")
    pid = browser_launcher.local_profile_holder(user_data_dir)
    if pid is None:
        return None
    try:
        return psutil.Process(pid)
    except psutil.NoSuchProcess:
        return None


def _debugging(proc: psutil.Process) -> bool:
    try:
        return any(arg.startswith(("--remote-debugging-", "--enable-automation", "--headless"))
                   for arg in proc.cmdline())
    except psutil.NoSuchProcess:
        return False
    except psutil.AccessDenied as exc:
        raise RuntimeError("Couldn't check the browser's control mode. Close Browser and try again.") from exc


def _open_interactive(executable: str, user_data_dir: str, url: str, display_env: dict[str, str]) -> subprocess.Popen:
    from tools.browser_session import build_browser_env

    env = build_browser_env()
    env.update(display_env)
    env.pop("WAYLAND_DISPLAY", None)
    if browser._is_snap(executable):
        env = browser.snap_env(env)
    argv = browser.dock_argv(executable, user_data_dir, interactive=True)
    if url:
        argv.extend(("--", url))
    return subprocess.Popen(argv, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, start_new_session=True)  # detached-spawn: ok — the screen owns the browser


def take_control(viewer_id: str, reason: str = "") -> lease.Lease:
    display_env = runtime.host_published_env()
    target = browser.dock_launch() if display_env.get("DISPLAY") else None
    if target is None:
        return lease.acquire(viewer_id, reason=reason)

    executable, user_data_dir = target
    with browser_launcher.shared_profile_lock(user_data_dir):
        current = _profile_browser(user_data_dir)
        if current is not None:
            if not x11_browser.has_window(current.pid, display_env):
                raise RuntimeError("Couldn't find this browser on the bot's screen. Close Browser and try again.")
            if not _debugging(current):
                return lease.acquire(viewer_id, reason=reason)
            if not browser_launcher.close_gracefully(user_data_dir, expected_pid=current.pid):
                raise RuntimeError("Couldn't close the bot's browser for sign-in. Close Browser and try again.")
        if chrome_profile.is_managed_copy(user_data_dir) and current is None:
            chrome_profile.prepare_launch(Path(user_data_dir))
        pending = lease.get()
        proc = _open_interactive(executable, user_data_dir, pending.ask_url, display_env)

        def launched() -> psutil.Process | None:
            found = _profile_browser(user_data_dir)
            if found is None and proc.poll() is not None:
                raise RuntimeError("Browser exited before it could open on the bot's screen.")
            return found

        ready = poll_until(launched, _BROWSER_WAIT_S, _POLL_S)
        if ready is None or _debugging(ready):
            raise RuntimeError("Couldn't open Browser for you. Try taking control again.")
        return lease.acquire(viewer_id, reason=reason)


def prepare_automation(user_data_dir: str) -> str | None:
    """Called under the shared-profile lock before the bot can attach or start Chromium."""
    if lease.human_holds():
        return "The person has control. Wait for them to hand the computer back."
    display_env = runtime.host_published_env()
    if not display_env.get("DISPLAY"):
        return None
    try:
        current = _profile_browser(user_data_dir)
        if current is None or _debugging(current):
            return None
        if x11_browser.request_close(current.pid, display_env) and poll_until(
            lambda: _profile_browser(user_data_dir) is None, _BROWSER_WAIT_S, _POLL_S,
        ):
            return None
    except (OSError, RuntimeError) as exc:
        return str(exc)
    return "Browser is still open from the handoff. Ask the person to quit Browser before trying again."
