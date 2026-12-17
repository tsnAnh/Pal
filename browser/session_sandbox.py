"""The bot's Chromium INSIDE the terminal backend's sandbox (Bot Desktop placed there).

Same browser a human takes over in the pane: the sandbox image's Playwright Chromium on the profile the
dock's Browser icon uses, on the sandbox screen's DISPLAY. Its DevTools port is the sandbox's loopback,
unreachable from this host (Docker bridge / ssh remote), so it is forwarded over the sandbox's exec
stream; Chromium's DevTools accepts any loopback ``Host`` header, port included.
"""

from __future__ import annotations

import json
import logging
import shlex
import subprocess
import threading
import time
from typing import Any, Optional


logger = logging.getLogger(__name__)

_LAUNCH_TIMEOUT_S = 60.0
_HOLDER_EXIT_GRACE_S = 8.0
# Sandbox Chromium this process launched, per shared key: ``(sandbox env, pid, start time, user-data-dir)``.
# Every session in that container attaches to it, whichever profile it serves, so it is stopped only when the
# LAST of them tears down (release_session_backend's in-use check on the shared ``launcher_key``); the env is
# kept so a teardown outside the owner's scope hits the right sandbox. The start time (``/proc/<pid>/stat``
# field 22, read inside the sandbox at launch) and the ``--user-data-dir`` token are the identity a stop
# re-checks there before signalling: a crashed Chromium's pid may name another job by then.
_launched: dict[str, tuple[Any, int, Optional[str], str]] = {}
_launched_lock = threading.Lock()
# Per shared key whose Chromium runs on a bot's host-synced profile copy: the home owning that copy, so the
# write-back after a stop lands in that bot's copy whichever scope the teardown runs in.
_copy_homes: dict[str, Any] = {}
# Per shared key: held across "is a browser running?" + launch + claim, and across the stop, so two sessions
# first using one container never both see no browser and both launch.
_key_locks: dict[str, threading.Lock] = {}
# Endpoints a liveness probe confirmed: ``cdp_url -> (id(env), sandbox port, forward failures then, when)``. A
# browser call re-probes after a connection through its forward failed, the sandbox was replaced, or the
# confirmation is older than _CONFIRMED_TTL_S (a relaunch on the same port that nothing connected to yet
# leaves no failure behind), so a healthy call spends no exec in the sandbox.
_confirmed: dict[str, tuple[int, int, int, float]] = {}
_CONFIRMED_TTL_S = 30.0
# Exit code of the liveness script when the sandbox answers "not running": no DevTools port file, or nothing
# listens on its port. Any other failure (docker/ssh transport error, timeout) says nothing about Chromium.
_GONE_RC = 3
GONE = "gone"
_STARTING_RC = 3
_EXITED_RC = 4


class SandboxBrowserError(RuntimeError):
    """The bot's browser on its own computer could not be brought up. The text is meant for the bot, which has
    the computer's screen to fall back on, so it never sends the owner to reinstall anything."""


def _sandbox():
    from bots.desktop import runtime as _bd_runtime
    env = _bd_runtime._sandbox_env(create=True)
    if env is None:
        raise SandboxBrowserError("the terminal backend's sandbox is not running, so there is nowhere to run "
                                  "the browser")
    published = _bd_runtime.published_env()
    if not published.get("DISPLAY"):
        # The sandbox died under a live screen: fail here rather than run headless in a dead sandbox or,
        # worse, fall back to the host.
        raise SandboxBrowserError("the screen inside the terminal backend's sandbox is gone; start it again")
    return env, published


def _live_devtools(env, user, udd: str):
    """One exec: ``(port, path)`` of the Chromium on ``udd`` while its DevTools port answers; ``GONE`` when the
    sandbox says it is not running (a crashed Chromium leaves a stale ``DevToolsActivePort`` behind); None
    when the exec itself failed or timed out, which proves nothing either way."""
    from terminal_backends import streams
    active = shlex.quote(f"{udd}/DevToolsActivePort")
    script = (f'[ -s {active} ] || exit {_GONE_RC}; p=$(head -n1 {active}); '
              f'( exec 3<>"/dev/tcp/127.0.0.1/$p" ) 2>/dev/null || exit {_GONE_RC}; cat {active}')
    try:
        proc = streams.run_in(env, ["bash", "-c", script], user=user, timeout=10)
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        logger.debug("sandbox browser liveness probe failed: %s", exc)
        return None
    if proc.returncode == _GONE_RC:
        return GONE
    lines = proc.stdout.decode("utf-8", "replace").splitlines() if proc.returncode == 0 else []
    if len(lines) >= 2 and lines[0].strip().isdigit() and lines[1].startswith("/devtools/browser/"):
        return int(lines[0].strip()), lines[1].strip()
    logger.debug("sandbox browser liveness probe inconclusive (exit %s)", proc.returncode)
    return None


def _shared_key(env, udd: str) -> str:
    """The launcher key every session on this container's Chromium shares. Keyed by the container, never by
    profile: profiles on one ``terminal.docker_shared_container_key`` share one browser, and each
    ``container_persistent: false`` session has its own. The env object is the container's identity in this
    process (its port forwards keep it alive, so the id is never reused while a session names it)."""
    return f"sandbox:{id(env):x}:{udd}"


# ``$p``'s start time (clock ticks since boot): field 22 of /proc/<pid>/stat, counted after the ``(comm)``
# field, which may itself hold spaces and parentheses. Empty when the sandbox has no /proc.
_START_TIME_OF_P = 's=$(cat /proc/"$p"/stat 2>/dev/null) && s=${s##*")"} && set -- $s && printf %s "${20}"'
# Exit code of the stop script when the pid is gone or no longer the browser this process launched.
_NOT_OURS_RC = 4
# Signal "$1" only while it is still the launched browser: same start time ("$2"), and its argv carries the
# launch's exact --user-data-dir token ("$3"). Check and signal in one exec inside the sandbox.
_STOP_SCRIPT = (
    f'p=$1; t=$({_START_TIME_OF_P}); [ -n "$t" ] && [ "$t" = "$2" ] || exit {_NOT_OURS_RC}; '
    f'ok=; while IFS= read -r -d "" a; do [ "$a" = "$3" ] && ok=1; done < /proc/"$p"/cmdline; '
    f'[ -n "$ok" ] || exit {_NOT_OURS_RC}; kill -"${{4:-TERM}}" "$p"'
)
# The Chromium holding ``$1`` as its user-data-dir, by the pid its ``SingletonLock`` names: printed as
# ``<pid> <start time>`` only while that pid's argv carries the exact --user-data-dir token, else exit 1.
_HOLDER_SCRIPT = (
    't=$(readlink "$1/SingletonLock") || exit 1; p=${t##*-}; case $p in ""|*[!0-9]*) exit 1;; esac; '
    'ok=; while IFS= read -r -d "" a; do [ "$a" = "--user-data-dir=$1" ] && ok=1; done '
    '< /proc/"$p"/cmdline 2>/dev/null; [ -n "$ok" ] || exit 1; '
    f'printf "%s %s\\n" "$p" "$({_START_TIME_OF_P})"'
)


# Clear Chromium's SingletonLock/SingletonCookie/SingletonSocket left in a persistent profile by a
# replaced container (different hostname) or dead browser (no live process naming --user-data-dir="$u").
# Keeps the lock intact when a live Chromium on THIS host still holds the profile, and never invokes rm
# unless a stale SingletonLock symlink was actually observed and still points to the same stale target.
_CLEAR_STALE_SINGLETON = (
    'if lk=$(readlink "$u/SingletonLock" 2>/dev/null); then '
    'live=; lh=${lk%-*}; lp=${lk##*-}; '
    'case "$lp" in ""|*[!0-9]*) ;; *) '
    'if [ "$lh" = "$(uname -n)" ] && [ -r "/proc/$lp/cmdline" ]; then '
    'while IFS= read -r -d "" a; do [ "$a" = "--user-data-dir=$u" ] && live=1 && break; done < "/proc/$lp/cmdline"; '
    'fi ;; esac; '
    'if [ -z "$live" ] && [ "$(readlink "$u/SingletonLock" 2>/dev/null)" = "$lk" ]; then '
    'rm -f "$u/SingletonLock" "$u/SingletonCookie" "$u/SingletonSocket"; '
    'fi; fi'
)


def _start_chromium(env, user, exe: str, udd: str, child_env: dict) -> tuple[int, Optional[str]]:
    """Launch detached in the sandbox; returns its sandbox pid and start time (None when unreadable)."""
    from browser.desktop_profile import SHARED_PROFILE_ARGS
    from browser.launcher import CHROMIUM_SANDBOX_BYPASS_ARGS, build_chromium_argv
    from terminal_backends import streams
    # Container: no user namespaces for Chromium's own sandbox, so the bypass flags always apply (this
    # host's facts say nothing about the sandbox); the shared-profile flags match the dock's icon.
    argv = build_chromium_argv(exe, udd, packaged=False, headed=True, sandbox_bypass=False,
                               extra_args=(*SHARED_PROFILE_ARGS, *CHROMIUM_SANDBOX_BYPASS_ARGS))
    argv = list(dict.fromkeys(argv))
    # setsid execs in place (a background child of a non-interactive shell leads no process group), so $! is
    # Chromium itself, and its start time is fixed from the fork on. Serialize stale-lock check + removal +
    # spawn across processes sharing udd with flock on a sibling lockfile, closing fd 9 in Chromium itself.
    script = (
        f'u={shlex.quote(udd)}; mkdir -p "$u" && '
        f'( {{ command -v flock >/dev/null 2>&1 && exec 9>"${{u%/}}.hermes-launch.lock" && flock -w 10 9 || true; }}; '
        f'rm -f "$u/DevToolsActivePort" && '
        f'{{ {_CLEAR_STALE_SINGLETON}; }} && '
        f'(setsid {shlex.join(argv)} >/dev/null 2>&1 9>&- & p=$!; echo "$p $({_START_TIME_OF_P})") )'
    )
    proc = streams.run_in(env, ["bash", "-c", script], child_env=child_env, user=user, timeout=30)
    last = proc.stdout.decode("utf-8", "replace").strip().splitlines()[-1:] if proc.returncode == 0 else []
    words = last[0].split() if last else []
    if not words or not words[0].isdigit():
        raise SandboxBrowserError("Chromium could not be started in the sandbox: "
                                  f"{proc.stderr.decode('utf-8', 'replace')[-500:]}")
    start = words[1] if len(words) > 1 and words[1].isdigit() else None
    return int(words[0]), start


_LAUNCH_PROBE = (f'f="$1/DevToolsActivePort"; if [ -s "$f" ]; then cat "$f"; exit 0; fi; '
                 f'kill -0 "$2" 2>/dev/null && exit {_STARTING_RC}; exit {_EXITED_RC}')


def _probe_launch(env, user, udd: str, pid: int) -> Optional[tuple[int, str]]:
    """The DevTools endpoint once Chromium ``pid`` wrote it; None while it is still starting. Raises when the
    process is gone without one: a launch on a profile another Chromium holds is forwarded to that one and
    exits at once, so waiting out the deadline would only hide it."""
    from terminal_backends import streams
    proc = streams.run_in(env, ["bash", "-c", _LAUNCH_PROBE, "hermes-sandbox-browser-probe", udd, str(int(pid))],
                          user=user, timeout=10)
    if proc.returncode == _EXITED_RC:
        raise SandboxBrowserError("Chromium closed itself right after it started, so the browser profile is held "
                                  "by a window that would not close.")
    lines = proc.stdout.decode("utf-8", "replace").splitlines() if proc.returncode == 0 else []
    if len(lines) >= 2 and lines[0].strip().isdigit() and lines[1].startswith("/devtools/browser/"):
        return int(lines[0].strip()), lines[1].strip()
    return None


def _wait_for_port(env, user, udd: str, pid: int) -> tuple[int, str]:
    deadline = time.monotonic() + _LAUNCH_TIMEOUT_S
    while time.monotonic() < deadline:
        try:
            found = _probe_launch(env, user, udd, pid)
        except subprocess.TimeoutExpired:
            found = None  # one slow exec is another not-ready answer; the deadline decides readiness
        if found:
            return found
        time.sleep(0.5)
    raise SandboxBrowserError("Chromium started but never opened its remote-control port within "
                              f"{int(_LAUNCH_TIMEOUT_S)} seconds.")


def _holder(env, user, udd: str) -> Optional[tuple[int, str]]:
    """``(pid, start time)`` of the live Chromium whose SingletonLock holds ``udd``, else None."""
    from terminal_backends import streams
    try:
        proc = streams.run_in(env, ["bash", "-c", _HOLDER_SCRIPT, "hermes-sandbox-browser-holder", udd],
                              user=user, timeout=10)
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        logger.debug("sandbox browser holder probe failed: %s", exc)
        return None
    words = proc.stdout.decode("utf-8", "replace").split() if proc.returncode == 0 else []
    return (int(words[0]), words[1]) if len(words) == 2 and all(w.isdigit() for w in words) else None


def _take_back_profile(env, user, udd: str) -> None:
    """A Chromium still holds the profile although no DevTools endpoint answers (hung, or started without one):
    it is useless to the browser tool and would swallow every launch on this profile, so it is closed, unless a
    person is working in it. The holder is signalled only while its pid still names that browser."""
    from bots.desktop import lease
    holder = _holder(env, user, udd)
    if holder is None:
        return
    if lease.human_holds():
        raise SandboxBrowserError("A person is using the Browser on your computer right now, so it cannot be "
                                  "taken over for automation. Ask them to hand control back.")
    logger.warning("browser: closing the sandbox Chromium pid %s on %s: it holds the profile with no DevTools "
                   "endpoint", holder[0], udd)
    for signal_name in ("TERM", "KILL"):
        _signal_launched((env, holder[0], holder[1], udd), signal_name)
        deadline = time.monotonic() + _HOLDER_EXIT_GRACE_S
        while _holder(env, user, udd) == holder and time.monotonic() < deadline:
            time.sleep(0.25)
        if _holder(env, user, udd) != holder:
            return
    raise SandboxBrowserError("The Browser on your computer is stuck and would not close.")


def _key_lock(key: str) -> threading.Lock:
    with _launched_lock:
        return _key_locks.setdefault(key, threading.Lock())


def _spawn_owned(env, user, udd: str, key: str, published: dict) -> int:
    """Launch the sandbox Chromium and own it under ``key`` from the moment it exists, before its port is
    up, so stop_sandbox_browser can always stop it; returns its sandbox pid."""
    from bots.desktop import sandbox_host
    from terminal_backends import streams
    exe = sandbox_host.chromium_executable(env)
    if not exe:
        raise SandboxBrowserError("the sandbox image has no Chromium to run the browser")
    child_env = {**sandbox_host.desktop_env(env, published), "TMPDIR": streams.sandbox_temp_dir(env)}
    from bots.desktop import sandbox_computer
    if udd == sandbox_computer.CONTAINER_PROFILE:
        from hermes_constants import get_hermes_home
        sandbox_computer.prepare_launch(env)
        with _launched_lock:
            _copy_homes[key] = get_hermes_home()
    pid, start = _start_chromium(env, user, exe, udd, child_env)
    with _launched_lock:
        _launched[key] = (env, pid, start, udd)
    return pid


def create_sandbox_session(cache_key: str) -> dict[str, Any]:
    """Session on the sandbox Chromium (attach to the running one, else launch it)."""
    from bots.desktop import sandbox_host
    from browser.session import _session_record
    from terminal_backends import streams
    env, published = _sandbox()
    user = sandbox_host._user_for(env)
    udd = sandbox_host.browser_profile_dir(env)
    key = _shared_key(env, udd)
    with _key_lock(key):
        found = _live_devtools(env, user, udd)
        if found is None:
            # Launching blind would wipe a live browser's DevToolsActivePort and lose to its singleton.
            raise SandboxBrowserError("the terminal backend's sandbox did not answer whether its browser is "
                                      "running; try again")
        spawned: Optional[int] = None
        try:
            if found is GONE:
                _take_back_profile(env, user, udd)
                spawned = _spawn_owned(env, user, udd, key, published)
                found = _wait_for_port(env, user, udd, spawned)
            local_port = streams.forward_port(env, found[0], user=user)
        except BaseException:
            if spawned is not None:  # a timeout, a failed forward or an interrupt must not leave it running unowned
                _stop_launched(key)
            raise
    info = _session_record("sb", f"ws://127.0.0.1:{local_port}{found[1]}", {"local": True, "sandbox": True})
    _confirm(info["cdp_url"], env, found[0])
    info.update(shared_profile=True, launcher_key=key)
    logger.info("Created sandbox browser session %s for %s", info["session_name"], cache_key)
    return info


def _confirm(cdp_url: str, env, port: int) -> None:
    from terminal_backends import streams
    _confirmed[cdp_url] = (id(env), port, streams.forward_failures(env, port), time.monotonic())


def sandbox_browser_alive(session_info: dict[str, Any]) -> bool:
    """The sandbox Chromium still serves this session's endpoint through the current port forward: False once
    the sandbox answers that it died, was relaunched (new DevTools path) or the sandbox was replaced (new
    forward). Re-probed only after a connection through the forward failed or the last confirmation expired;
    a probe that cannot reach the sandbox keeps the session."""
    from bots.desktop import runtime as _bd_runtime, sandbox_host
    from terminal_backends import streams
    env = _bd_runtime._sandbox_env(create=False)
    if env is None:
        return False
    cdp_url = session_info.get("cdp_url") or ""
    confirmed = _confirmed.get(cdp_url)
    if (confirmed and confirmed[0] == id(env) and streams.forward_failures(env, confirmed[1]) == confirmed[2]
            and time.monotonic() - confirmed[3] < _CONFIRMED_TTL_S):
        return True
    try:
        user = sandbox_host._user_for(env)
        udd = sandbox_host.browser_profile_dir(env)
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        logger.debug("sandbox browser liveness probe failed: %s", exc)
        return True
    found = _live_devtools(env, user, udd)
    if found is None:
        return True
    if found is GONE or cdp_url != f"ws://127.0.0.1:{streams.forward_port(env, found[0], user=user)}{found[1]}":
        _confirmed.pop(cdp_url, None)
        return False
    _confirm(cdp_url, env, found[0])
    return True


def stop_sandbox_browser(session_info: dict[str, Any]) -> None:
    """SIGTERM the sandbox Chromium this process launched on the session's shared key (best effort; the
    sandbox's lifetime bounds it). The caller guarantees no other live session uses it."""
    _confirmed.pop(session_info.get("cdp_url") or "", None)
    key = session_info.get("launcher_key") or ""
    with _key_lock(key):
        _stop_launched(key)


def _stop_launched(key: str) -> None:
    with _launched_lock:
        launched = _launched.pop(key, None)
        copy_home = _copy_homes.pop(key, None)
    if launched is None:
        return
    if copy_home is None:
        _signal_launched(launched)
        return
    from hermes_constants import reset_hermes_home_override, set_hermes_home_override
    from bots.desktop import sandbox_computer
    env, pid, start, _udd = launched
    token = set_hermes_home_override(copy_home)
    try:
        if sandbox_computer.close_chrome(env, expected=(pid, start)):
            sandbox_computer.write_back_after_exit(env, wait=0.0)
    finally:
        reset_hermes_home_override(token)


def request_browser_close(env: Any, udd: str) -> bool:
    """Ask the sandbox browser to flush its profile and exit instead of sending SIGTERM."""
    from websockets.exceptions import ConnectionClosed, WebSocketException
    from websockets.sync.client import connect

    from bots.desktop import sandbox_host
    from terminal_backends import streams

    try:
        user = sandbox_host._user_for(env)
        found = _live_devtools(env, user, udd)
        if found is None or found == GONE:
            return False
        local_port = streams.forward_port(env, found[0], user=user)
        with connect(f"ws://127.0.0.1:{local_port}{found[1]}", open_timeout=4, close_timeout=1, proxy=None) as ws:
            ws.send('{"id":1,"method":"Browser.close"}')
            try:
                return 'result' in json.loads(ws.recv(timeout=4))
            except ConnectionClosed:
                # Chromium may drop CDP before it acknowledges the close. The
                # caller independently verifies that the process actually exited.
                return True
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired, WebSocketException) as exc:
        logger.debug("Bot Computer: could not close sandbox Chromium over CDP: %s", exc)
        return False


def _signal_launched(launched: tuple[Any, int, Optional[str], str], signal_name: str = "TERM") -> None:
    from bots.desktop import sandbox_host
    from terminal_backends import streams
    env, pid, start, udd = launched
    if start is None:
        logger.warning("browser: leaving sandbox Chromium pid %s running: its start time could not be read at "
                       "launch, so the pid cannot be proven to still be that browser", pid)
        return
    argv = ["bash", "-c", _STOP_SCRIPT, "hermes-sandbox-browser-stop", str(int(pid)), start, f"--user-data-dir={udd}",
            signal_name]
    try:
        proc = streams.run_in(env, argv, user=sandbox_host._user_for(env), timeout=15)
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        logger.debug("sandbox browser stop for pid %s failed: %s", pid, exc)
        return
    if proc.returncode == _NOT_OURS_RC:
        logger.info("browser: not signalling sandbox pid %s: it is gone or no longer the Chromium launched on %s",
                    pid, udd)
    elif proc.returncode != 0:
        logger.debug("sandbox browser stop for pid %s exited %s", pid, proc.returncode)
