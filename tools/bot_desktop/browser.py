"""The bot's browser on its Bot Desktop: one executable, one persistent user-data-dir per profile.

The gateway desktop uses a single interactive browser for the owner and the bot.
The sandbox dock has a separate launch path for a browser controlled through DevTools.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
from pathlib import Path
from typing import Optional, Sequence

from hermes_platform.host.runtime import no_new_privileges
from tools.bot_desktop import runtime

logger = logging.getLogger(__name__)

DISK_CACHE_BYTES = 256 * 1024 * 1024

_SYSTEM_BROWSERS = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser")
_SNAP_BIN_DIR = "/snap/bin"
_SNAP_ROOT = "/snap"
_ICON_ROOT = "/usr/share/icons"
_HICOLOR_SIZES = ("256x256", "128x128", "64x64", "48x48", "32x32", "22x22")
_HICOLOR_NAMES = ("chromium-browser", "chromium", "google-chrome")
_THEME_ICONS = ("internet-web-browser", "web-browser")
SHIPPED_ICON = Path(__file__).with_name("browser-icon.svg")


def profile_dir() -> Path:
    """User-data-dir the bot's browser uses on this profile's screen. ``browser.user_data_dir`` pins your own:
    ``~`` expands, and a relative path is anchored at this profile's HERMES_HOME (where the rest of the screen's
    state lives), so ``pin`` means ``<HERMES_HOME>/pin`` and two profiles never share one jar by accident."""
    from tools.browser_session_cloud import user_data_dir
    override = user_data_dir()
    if override:
        return Path(override)
    exe = executable()
    if exe and _is_snap(exe):
        return _snap_home() / "browser-profile"
    return runtime.state_dir() / "browser-profile"


def executable() -> Optional[str]:
    """The Chromium the bot runs: an explicit ``browser.executable_path``, else the packaged Chromium, else a
    system Chrome/Chromium. ``None`` when there is none."""
    from tools.browser_session_cloud import executable_path
    explicit = executable_path()
    if explicit and os.access(explicit, os.X_OK) and not _is_headless_shell(explicit):
        return explicit
    return _managed_executable() or _system_executable()


def _managed_executable() -> Optional[str]:
    from hermes_cli.browser_runtime import chromium_executable

    exe = chromium_executable(allow_override=False)
    return exe if exe and os.access(exe, os.X_OK) and not _is_headless_shell(exe) else None


def _is_headless_shell(exe: str) -> bool:
    """Playwright's ``chrome-headless-shell`` can drive pages but cannot open a window; trusting such an
    override blindly would pin a windowless binary to the dock's Browser icon."""
    return "headless" in os.path.basename(exe).lower() or "headless_shell" in exe


def _system_executable() -> Optional[str]:
    """A service's PATH rarely carries ``/snap/bin``, where Ubuntu's Chromium snap lives. Under NoNewPrivileges
    a snap cannot start (snap-confine is setuid: exit 46 'cannot run snap applications'), so it is skipped."""
    path = os.pathsep.join((os.environ.get("PATH", os.defpath), _SNAP_BIN_DIR))
    found = (shutil.which(name, path=path) for name in _SYSTEM_BROWSERS)
    unstartable_snaps = no_new_privileges()
    return next((exe for exe in found if exe and not (unstartable_snaps and _is_snap(exe))), None)


def _snap_home() -> Path:
    return Path.home() / "snap" / "chromium" / "common" / "hermes-bot-desktop" / runtime._profile_name()


def dock_icon(exe: str) -> str:
    """``Icon=`` for the dock's Browser entry that this host can draw: the browser's own icon file, else a
    theme name the installed theme has, else the icon Hermes ships (a theme without it renders a blank page)."""
    import glob
    snap_gui = glob.glob(f"{_SNAP_ROOT}/{os.path.basename(exe)}/current/meta/gui/*.png") if _is_snap(exe) else []
    hicolor = [f"{_ICON_ROOT}/hicolor/{size}/apps/{icon}.png" for icon in _HICOLOR_NAMES for size in _HICOLOR_SIZES]
    hicolor += [f"{_ICON_ROOT}/hicolor/scalable/apps/{icon}.svg" for icon in _HICOLOR_NAMES]
    if found := next((c for c in (*sorted(snap_gui), *hicolor) if os.path.isfile(c)), None):
        return found
    for theme_icon in _THEME_ICONS:
        if glob.glob(f"{_ICON_ROOT}/**/{theme_icon}.*", recursive=True):
            return theme_icon
    return str(SHIPPED_ICON)


def snap_xauthority() -> Path:
    return _snap_home() / "Xauthority"


def sync_snap_xauthority() -> None:
    """Copy the screen's X cookie to where a snap-confined browser may read it (strict confinement cannot read
    ``~/.hermes``). Mode 0600 in a 0700 directory, replaced on every screen start; the content is never read
    into a log."""
    target = snap_xauthority()
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = target.with_name(target.name + ".new")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as out:
        out.write((runtime.state_dir() / "Xauthority").read_bytes())
    os.replace(tmp, target)


def remove_snap_xauthority() -> None:
    snap_xauthority().unlink(missing_ok=True)


def snap_env(env: dict[str, str]) -> dict[str, str]:
    """``env`` with ``XAUTHORITY`` on the snap-readable cookie copy. Raises in plain words when it cannot be
    made: a snap browser without it cannot reach the screen, and headless would hide that."""
    try:
        sync_snap_xauthority()
    except OSError as exc:
        raise RuntimeError("The browser is a snap, and snap confinement cannot read the bot screen's X authority; "
                           f"Hermes could not place a copy where the snap may read it ({exc.strerror or 'I/O error'}). "
                           "Set browser.executable_path to a non-snap Chromium, or fix the permissions of "
                           f"{snap_xauthority().parent}.") from exc
    return {**env, "XAUTHORITY": str(snap_xauthority())}


def _is_snap(exe: str) -> bool:
    """A snap-confined browser cannot write hidden directories under HOME (``~/.hermes``), only ``~/snap/<name>/common``."""
    return os.path.dirname(exe) == _SNAP_BIN_DIR or os.path.basename(os.path.realpath(exe)) == "snap"


def dock_launch() -> Optional[tuple[str, str]]:
    """``(executable, user_data_dir)`` for the dock's Browser icon, or ``None`` when no Chromium exists."""
    exe = executable()
    return (exe, str(profile_dir())) if exe else None


# The sandbox's dock launch and CDP launcher share these flags. The file-picker flag keeps downloads within
# the page because browser_exec cannot see the separate GTK file dialog.
SHARED_PROFILE_ARGS = ("--test-type", "--start-maximized", "--disable-blink-features=FileSystemAccessLocal",
                       f"--disk-cache-size={DISK_CACHE_BYTES}")


def dock_argv(exe: str, user_data_dir: str, *, sandbox_bypass: Optional[bool] = None,
              interactive: bool = False) -> list[str]:
    """Start the gateway's interactive Browser, or the attachable Chromium for sandbox desktops.
    Both use the same profile and sandbox policy as the bot's launch."""
    from tools.browser_launcher import CHROMIUM_SANDBOX_BYPASS_ARGS, needs_chromium_sandbox_bypass
    mode_args = ("--restore-last-session", "--disable-background-mode", "--start-maximized",
                 f"--disk-cache-size={DISK_CACHE_BYTES}") if interactive else (
                     "--remote-debugging-port=0", *SHARED_PROFILE_ARGS)
    return [exe, f"--user-data-dir={user_data_dir}", "--no-first-run", "--no-default-browser-check", *mode_args,
            *(CHROMIUM_SANDBOX_BYPASS_ARGS if (needs_chromium_sandbox_bypass() if sandbox_bypass is None
                                              else sandbox_bypass) else ())]


def dock_wrapper(user_data_dir: str, exe: str = "") -> tuple[str, ...]:
    snap = ("env", f"XAUTHORITY={snap_xauthority()}") if exe and _is_snap(exe) else ()
    return (*snap, *_managed_wrapper(user_data_dir))


def _managed_wrapper(user_data_dir: str) -> tuple[str, ...]:
    from tools.bot_desktop import chrome_profile
    if not chrome_profile.is_managed_copy(user_data_dir):
        return ()
    from hermes_cli._launchers import installation_command
    from hermes_cli._startup_fast import project_root_str
    from hermes_constants import get_hermes_home
    command = installation_command(Path(project_root_str()), module="tools.bot_desktop.chrome_profile")
    return ("env", f"HERMES_HOME={get_hermes_home()}", *command, "run", "--")


def dock_exec_line(exe: str, user_data_dir: str, *, sandbox_bypass: Optional[bool] = None,
                   wrapper: Sequence[str] = (), interactive: bool = False) -> str:
    """The ``Exec=`` line of the dock's ``.desktop`` entry. Every argument is double-quoted per the
    Desktop Entry spec (a browser under ``/opt/Google Chrome/`` or a profile under a spaced HERMES_HOME
    otherwise splits into garbage): inside the quotes ``" ` $ \\`` are backslash-escaped, and because the
    value is itself a string field, each of those backslashes is escaped once more."""
    def quote(arg: str) -> str:
        quoted = "".join("\\" + ch if ch in '"`$\\' else ch for ch in arg)
        return '"' + quoted.replace("\\", "\\\\") + '"'
    argv = [*wrapper, *dock_argv(exe, user_data_dir, sandbox_bypass=sandbox_bypass, interactive=interactive)]
    return "Exec=" + " ".join(quote(arg) for arg in argv)


def open_ask_page() -> None:
    """Open a pending page on a fresh Browser. Preserve the active tab and form state if Browser is already open."""
    from tools.bot_desktop import chrome_profile, lease

    pending = lease.get()
    if pending.holder == lease.HUMAN or not pending.ask_url or not runtime.host_published_env().get("DISPLAY"):
        return
    launch = dock_launch()
    if launch is None:
        return
    exe, udd = launch
    if chrome_profile.chrome_running(Path(udd)):
        return
    from tools.browser_session import build_browser_env
    env = build_browser_env()
    if not env.get("DISPLAY"):
        return
    argv = [*dock_wrapper(udd, exe), *dock_argv(exe, udd, interactive=True), "--", pending.ask_url]
    try:
        subprocess.Popen(argv, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)  # detached-spawn: ok — the screen owns the browser
    except OSError as exc:
        logger.warning("Bot Desktop: could not open Browser for the handoff: %s", exc.strerror or type(exc).__name__)


def close_for_screen_stop(display_env: dict[str, str]) -> None:
    """Give Chromium time to flush its profile while the window manager can still close it."""
    from agent.deadline import poll_until
    from tools.browser_launcher import local_profile_holder
    from tools.bot_desktop.x11_browser import request_close

    user_data_dir = str(profile_dir())
    pid = local_profile_holder(user_data_dir)
    if pid is not None and request_close(pid, display_env):
        poll_until(lambda: local_profile_holder(user_data_dir) != pid, 5.0, 0.1)
