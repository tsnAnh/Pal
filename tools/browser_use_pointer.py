"""Moves the mouse pointer of a bot's own screen along with the clicks and scrolls of browser_exec.

CDP input reaches the page without touching the X pointer, so whoever watches the screen sees a page change by
itself. Loaded by file path inside the harness process like ``browser_use_shot``: it imports nothing from Hermes.
"""

from __future__ import annotations

import ctypes
import functools
import logging
import time
from typing import Any, Callable, Optional

GLIDE_STEPS = 12
GLIDE_STEP_S = 0.012
_SHOWN = frozenset({"mousePressed", "mouseMoved", "mouseWheel"})
_PAGE_ORIGIN_JS = (
    "document.visibilityState === 'visible' ? [screenX + (outerWidth - innerWidth * devicePixelRatio) / 2, "
    "screenY + outerHeight - innerHeight * devicePixelRatio, devicePixelRatio] : null")
_log = logging.getLogger("hermes_browser_use_pointer")


class XPointer:
    """The pointer of the X display this process's ``DISPLAY`` names."""

    def __init__(self) -> None:
        self._x = ctypes.CDLL("libX11.so.6")
        self._x.XOpenDisplay.restype = ctypes.c_void_p
        self._x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        self._x.XDefaultRootWindow.restype = ctypes.c_ulong
        self._x.XWarpPointer.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_int, ctypes.c_int,
                                         ctypes.c_uint, ctypes.c_uint, ctypes.c_int, ctypes.c_int]
        self._x.XQueryPointer.argtypes = [ctypes.c_void_p, ctypes.c_ulong, *[ctypes.c_void_p] * 7]
        self._x.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
        self._display = self._x.XOpenDisplay(None)
        if not self._display:
            raise OSError("the screen's X display cannot be opened")
        self._root = self._x.XDefaultRootWindow(self._display)

    def position(self) -> tuple[int, int]:
        root, child, mask = ctypes.c_ulong(), ctypes.c_ulong(), ctypes.c_uint()
        x, y, win_x, win_y = (ctypes.c_int() for _ in range(4))
        self._x.XQueryPointer(self._display, self._root, *map(ctypes.byref, (root, child, x, y, win_x, win_y, mask)))
        return x.value, y.value

    def move(self, x: int, y: int) -> None:
        self._x.XWarpPointer(self._display, 0, self._root, 0, 0, 0, 0, x, y)
        self._x.XSync(self._display, 0)


def glide(pointer: Any, x: int, y: int, sleep: Callable[[float], None] = time.sleep) -> None:
    from_x, from_y = pointer.position()
    if (from_x, from_y) == (x, y):
        return
    for step in range(1, GLIDE_STEPS + 1):
        part = step / GLIDE_STEPS
        eased = part * part * (3 - 2 * part)
        pointer.move(round(from_x + (x - from_x) * eased), round(from_y + (y - from_y) * eased))
        sleep(GLIDE_STEP_S)


def make_cdp(cdp: Callable[..., Any], pointer: Any, to_front: Callable[[], None]) -> Callable[..., Any]:
    """The harness's ``cdp`` with every mouse event of the attached tab shown on the screen first."""
    def show(x: float, y: float) -> None:
        to_front()
        origin = (cdp("Runtime.evaluate", expression=_PAGE_ORIGIN_JS, returnByValue=True).get("result") or {}).get("value")
        if origin:
            left, top, scale = origin
            glide(pointer, round(left + x * scale), round(top + y * scale))

    @functools.wraps(cdp)
    def cdp_with_pointer(method, session_id=None, *args, **params):
        if method == "Input.dispatchMouseEvent" and session_id is None and params.get("type") in _SHOWN:
            try:
                show(params["x"], params["y"])
            # Only what a watcher sees is lost; the event itself still goes to the page.
            except (RuntimeError, OSError, KeyError, TypeError, ValueError) as exc:
                _log.debug("pointer not shown: %s", exc)
        return cdp(method, session_id, *args, **params)
    return cdp_with_pointer


def install(helpers: Any, to_front: Callable[[], None], pointer: Optional[Any] = None) -> None:
    try:
        pointer = pointer or XPointer()
    except OSError as exc:
        _log.debug("pointer not shown: %s", exc)
        return
    helpers.cdp = make_cdp(helpers.cdp, pointer, to_front)
