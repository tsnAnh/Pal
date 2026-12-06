"""Ask the window manager to close a verified browser's windows on a Bot Desktop X11 display.

Human takeover hands the browser a normal, unautomated session; to take it back the gateway closes the
windows the way a person would (EWMH ``_NET_CLOSE_WINDOW``, which the window manager turns into
``WM_DELETE_WINDOW``), so Chromium shuts down on its own path and flushes cookies and session state. Nothing
here signals a process or destroys a window.

libX11 reads ``XAUTHORITY`` from the process environment, and one gateway serves many profiles, so the X
conversation runs in a short-lived ``python -I`` child of this very file that is given exactly ``DISPLAY`` and
``XAUTHORITY``. The gateway's own environment is never touched, and an Xlib fatal I/O error (which exits the
process) takes down only that child.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import subprocess
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Optional

CLOSE_TIMEOUT_S = 1.0
_CHILD_ENV_KEYS = ("DISPLAY", "XAUTHORITY")
_EXIT_DISPATCHED, _EXIT_NO_WINDOW, _EXIT_FAILED = 0, 1, 2

_XA_CARDINAL = 6
_XA_ATOM = 4
_XA_WINDOW = 33
_CLIENT_MESSAGE = 33
_SUBSTRUCTURE_NOTIFY = 1 << 19
_SUBSTRUCTURE_REDIRECT = 1 << 20
_SOURCE_DIRECT_USER_ACTION = 2
_PROPERTY_LONGS = 1 << 16


def request_close(pid: int, display_env: Mapping[str, str]) -> bool:
    """Ask the window manager to close every window ``pid`` owns on ``display_env["DISPLAY"]``, authenticating
    with ``display_env["XAUTHORITY"]``. ``True`` once at least one close request was dispatched; that is not
    proof the browser has exited, so the caller still waits for the process to go. ``False`` when the display
    is unreachable, the window manager lacks ``_NET_CLOSE_WINDOW``, ``pid`` has no managed window, or the helper
    takes longer than :data:`CLOSE_TIMEOUT_S`. ``pid`` must already be verified as the bot browser's."""
    return _run("close", pid, display_env)


def has_window(pid: int, display_env: Mapping[str, str]) -> bool:
    """Confirm that the browser owns a top-level window on this Bot Desktop display."""
    return _run("probe", pid, display_env)


def _run(action: str, pid: int, display_env: Mapping[str, str]) -> bool:
    display = display_env.get("DISPLAY")
    if pid <= 1 or not display:
        return False
    env = {key: display_env[key] for key in _CHILD_ENV_KEYS if display_env.get(key)}
    try:
        done = subprocess.run([sys.executable, "-I", str(Path(__file__).resolve()), action, str(pid)], env=env,
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              timeout=CLOSE_TIMEOUT_S, check=False)
    except (subprocess.TimeoutExpired, OSError):
        return False
    return done.returncode == _EXIT_DISPATCHED


class _ClientMessage(ctypes.Structure):
    _fields_ = [("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("send_event", ctypes.c_int),
                ("display", ctypes.c_void_p), ("window", ctypes.c_ulong), ("message_type", ctypes.c_ulong),
                ("format", ctypes.c_int), ("data", ctypes.c_long * 5)]


class _Event(ctypes.Union):
    _fields_ = [("client_message", _ClientMessage), ("pad", ctypes.c_long * 24)]


def _load_xlib() -> Optional[ctypes.CDLL]:
    name = ctypes.util.find_library("X11")
    if not name:
        return None
    xlib = ctypes.CDLL(name)
    xlib.XOpenDisplay.restype = ctypes.c_void_p
    xlib.XOpenDisplay.argtypes = [ctypes.c_char_p]
    xlib.XCloseDisplay.argtypes = [ctypes.c_void_p]
    xlib.XDefaultRootWindow.restype = ctypes.c_ulong
    xlib.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
    xlib.XInternAtom.restype = ctypes.c_ulong
    xlib.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
    xlib.XGetWindowProperty.restype = ctypes.c_int
    xlib.XGetWindowProperty.argtypes = [
        ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_long, ctypes.c_long, ctypes.c_int,
        ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_int),
        ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_void_p)]
    xlib.XFree.argtypes = [ctypes.c_void_p]
    xlib.XSendEvent.restype = ctypes.c_int
    xlib.XSendEvent.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_long,
                                ctypes.POINTER(_Event)]
    xlib.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
    handler = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)
    xlib.XSetErrorHandler.argtypes = [handler]
    xlib.XSetErrorHandler.restype = ctypes.c_void_p
    xlib._ignore_x_errors = handler(lambda _display, _event: 0)
    xlib.XSetErrorHandler(xlib._ignore_x_errors)
    return xlib


def _longs(xlib: ctypes.CDLL, display: int, window: int, prop: int, kind: int) -> list[int]:
    actual_type, actual_format = ctypes.c_ulong(), ctypes.c_int()
    count, remaining, data = ctypes.c_ulong(), ctypes.c_ulong(), ctypes.c_void_p()
    status = xlib.XGetWindowProperty(display, window, prop, 0, _PROPERTY_LONGS, 0, kind, ctypes.byref(actual_type),
                                     ctypes.byref(actual_format), ctypes.byref(count), ctypes.byref(remaining),
                                     ctypes.byref(data))
    if status != 0 or not data.value:
        return []
    try:
        if actual_type.value != kind or actual_format.value != 32:
            return []
        return list(ctypes.cast(data, ctypes.POINTER(ctypes.c_long))[: count.value])
    finally:
        xlib.XFree(data)


def _pid_windows(xlib: ctypes.CDLL, display: int, pid: int, root: int) -> list[int]:
    owner_atom = xlib.XInternAtom(display, b"_NET_WM_PID", 0)
    clients = xlib.XInternAtom(display, b"_NET_CLIENT_LIST", 0)
    return [window for window in _longs(xlib, display, root, clients, _XA_WINDOW)
            if _longs(xlib, display, window, owner_atom, _XA_CARDINAL)[:1] == [pid]]


def _close_windows(xlib: ctypes.CDLL, display: int, root: int, windows: list[int]) -> bool:
    close_atom = xlib.XInternAtom(display, b"_NET_CLOSE_WINDOW", 0)
    supported = xlib.XInternAtom(display, b"_NET_SUPPORTED", 0)
    if close_atom not in _longs(xlib, display, root, supported, _XA_ATOM):
        return False
    for window in windows:
        event = _Event()
        message = event.client_message
        message.type, message.window, message.message_type, message.format = _CLIENT_MESSAGE, window, close_atom, 32
        message.data[0], message.data[1] = 0, _SOURCE_DIRECT_USER_ACTION
        xlib.XSendEvent(display, root, 0, _SUBSTRUCTURE_REDIRECT | _SUBSTRUCTURE_NOTIFY, ctypes.byref(event))
    xlib.XSync(display, 0)
    return bool(windows)


def _main(argv: Sequence[str]) -> int:
    import os
    if len(argv) != 3 or argv[1] not in ("close", "probe") or not argv[2].isdigit() or not os.environ.get("DISPLAY"):
        return _EXIT_FAILED
    xlib = _load_xlib()
    display = xlib.XOpenDisplay(None) if xlib else None
    if not display:
        return _EXIT_FAILED
    try:
        root = xlib.XDefaultRootWindow(display)
        windows = _pid_windows(xlib, display, int(argv[2]), root)
        if argv[1] == "probe":
            return _EXIT_DISPATCHED if windows else _EXIT_NO_WINDOW
        return _EXIT_DISPATCHED if _close_windows(xlib, display, root, windows) else _EXIT_NO_WINDOW
    finally:
        xlib.XCloseDisplay(display)


if __name__ == "__main__":
    sys.exit(_main(sys.argv))
