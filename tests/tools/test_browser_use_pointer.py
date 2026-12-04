"""The pointer of a bot's own screen follows browser_exec's mouse events (tools/browser_use_pointer.py)."""

import pytest

from tools import browser_use_pointer as bup


class _Pointer:
    def __init__(self):
        self.path = [(0, 0)]

    def position(self):
        return self.path[-1]

    def move(self, x, y):
        self.path.append((x, y))


def _harness(origin):
    sent, pointer = [], _Pointer()

    def cdp(method, session_id=None, **params):
        sent.append((method, params.get("type"), pointer.position()))
        if isinstance(origin, Exception) and method == "Runtime.evaluate":
            raise origin
        return {"result": {"value": origin}} if method == "Runtime.evaluate" else {}
    return bup.make_cdp(cdp, pointer, lambda: None), sent, pointer


@pytest.mark.parametrize("kind", ["mousePressed", "mouseMoved", "mouseWheel"])
def test_the_pointer_is_at_the_spot_before_the_page_gets_the_event(kind):
    cdp, sent, _ = _harness([10, 100, 2])
    cdp("Input.dispatchMouseEvent", type=kind, x=30, y=40)
    assert sent[-1] == ("Input.dispatchMouseEvent", kind, (70, 180))


@pytest.mark.parametrize("origin", [None, RuntimeError("no page"), OSError("daemon gone")])
def test_a_page_nobody_can_see_still_gets_the_event(origin):
    cdp, sent, pointer = _harness(origin)
    cdp("Input.dispatchMouseEvent", type="mousePressed", x=30, y=40)
    assert sent[-1][:2] == ("Input.dispatchMouseEvent", "mousePressed")
    assert pointer.path == [(0, 0)]


def test_other_calls_and_other_targets_do_not_move_the_pointer():
    cdp, sent, pointer = _harness([0, 0, 1])
    cdp("Page.navigate", url="https://example.com")
    cdp("Input.dispatchMouseEvent", type="mouseReleased", x=1, y=1)
    cdp("Input.dispatchMouseEvent", "other-target", type="mousePressed", x=1, y=1)
    assert pointer.path == [(0, 0)] and len(sent) == 3
