"""Regression tests for the cua-driver verify → escalate ladder.

Covers NousResearch/hermes-agent#67052:
  - Phase A: cua-driver structured verdicts (verified/effect/escalation/code/
    degraded/path) are preserved through ActionResult and surfaced in the
    model-facing response, additively (old drivers omit them cleanly).
  - Phase B: delivery_mode is model-reachable, capability-gated, and refuses
    with foreground_unsupported on an old driver rather than silently
    downgrading to background.
  - Phase C: foreground approval is scoped by (action, delivery_mode) and by
    the shared gate's session key, so a background approval never silently
    authorizes foreground and one run's unlock never leaks into another.

Stdlib + pytest + unittest.mock only. No live cua-driver, no network.
"""

from __future__ import annotations

import json
from typing import Any, Dict, Optional
from unittest.mock import patch

import pytest
from tests.computer_use_fakes import NoopBackend, reset_backend


@pytest.fixture(autouse=True)
def _reset():
    reset_backend()
    yield
    reset_backend()


# ---------------------------------------------------------------------------
# Phase A — structured verdict normalization (_action_result_from)
# ---------------------------------------------------------------------------

class _FakeSession:
    """Minimal cua-driver session stub returning a canned tool result."""

    def __init__(
        self,
        out: dict[str, Any],
        capabilities: Optional[set] = None,
        input_properties: Optional[dict[str, set]] = None,
    ):
        self._out = out
        self._caps = capabilities or set()
        self._input_properties = input_properties or {}
        self.last_args: dict[str, Any] = {}
        self.calls = []

    def call_tool(self, name: str, args: dict[str, Any], timeout: float = 30.0):
        self.last_args = args
        self.calls.append((name, dict(args)))
        return self._out

    def supports_capability(self, capability: str, tool: Optional[str] = None) -> bool:
        return capability in self._caps

    def supports_input_property(self, tool: str, property_name: str) -> bool:
        return property_name in self._input_properties.get(tool, set())

    def _has_tool(self, name: str) -> bool:
        return name == "bring_to_front"


def _make_backend(session: _FakeSession):
    from tools.computer_use.cua_backend import CuaDriverBackend
    be = CuaDriverBackend.__new__(CuaDriverBackend)
    be._session = session               # type: ignore[attr-defined]
    be._session_id = "test-run"          # type: ignore[attr-defined]
    be._snapshot_tokens = {}             # type: ignore[attr-defined]
    be._invalidated_indices = set()
    be._write_only_indices = set()
    be._snapshot_elements, be._snapshot_read = {}, None  # type: ignore[attr-defined]
    be._active_pid = 4242                # type: ignore[attr-defined]
    be._active_window_id = 7             # type: ignore[attr-defined]
    return be


def test_confirmed_verdict_is_preserved():
    out = {
        "isError": False, "data": {"message": "ok"},
        "structuredContent": {"verified": True, "effect": "confirmed", "path": "ax"},
    }
    be = _make_backend(_FakeSession(out))
    res = be.click(element=3)
    assert res.ok is True
    assert res.verified is True
    assert res.effect == "confirmed"
    assert res.path == "ax"
    assert res.escalation is None


def test_suspected_noop_carries_escalation():
    out = {
        "isError": False, "data": {},
        "structuredContent": {
            "effect": "suspected_noop",
            "escalation": {"recommended": "foreground", "reason": "occluded renderer"},
            "code": "background_unavailable",
        },
    }
    be = _make_backend(_FakeSession(out))
    res = be.click(element=3)
    assert res.effect == "suspected_noop"
    assert res.escalation == {"recommended": "foreground", "reason": "occluded renderer"}
    assert res.code == "background_unavailable"
    # transport ok, but semantically not confirmed
    assert res.verified is None


def test_unverifiable_distinct_from_success_and_failure():
    out = {
        "isError": False, "data": {},
        "structuredContent": {"effect": "unverifiable", "verified": False, "path": "x11_pixel"},
    }
    be = _make_backend(_FakeSession(out))
    res = be.click(x=10, y=20)
    assert res.ok is True            # transport succeeded
    assert res.verified is False     # ... but not confirmed
    assert res.effect == "unverifiable"


def test_degraded_capture_signal_preserved():
    out = {
        "isError": False, "data": {},
        "structuredContent": {"effect": "suspected_noop", "degraded": True,
                              "escalation": {"recommended": "px", "reason": "empty tree"}},
    }
    be = _make_backend(_FakeSession(out))
    res = be.scroll(direction="down", element=1)
    assert res.degraded is True
    assert res.escalation["recommended"] == "px"


def test_old_driver_without_structured_content_is_clean():
    """A driver that returns no structuredContent leaves every verdict field
    None — unchanged behavior, no crash."""
    out = {"isError": False, "data": {"message": "done"}, "structuredContent": None}
    be = _make_backend(_FakeSession(out))
    res = be.click(element=3)
    assert res.ok is True
    assert res.message == "done"
    assert res.verified is None
    assert res.effect is None
    assert res.escalation is None
    assert res.code is None
    assert res.path is None


@pytest.mark.parametrize("code", ["timeout_outcome_unknown", "transport_outcome_unknown"])
def test_lost_input_reply_requires_observation_before_retry(code):
    from tools.computer_use.backend import ActionResult
    from tools.computer_use.cua_backend_session import _outcome_unknown
    from tools.computer_use.tool import _step_stops, _text_response

    response = _outcome_unknown("click", TimeoutError(), code)
    result = _make_backend(_FakeSession(response)).click(element=3)
    payload = json.loads(_text_response(result))
    assert not payload["ok"] and payload["code"] == code
    assert payload["verdict"]["decision"] == "verify_fresh_state"
    assert "may have" in payload["verdict"]["hint"]
    assert "recommended" not in payload["verdict"]
    assert _step_stops(payload)
    # Even a transport marked successful cannot authorize the next input.
    uncertain = ActionResult(ok=True, action="click", code=code)
    assert _step_stops(json.loads(_text_response(uncertain)))
    confirmed = ActionResult(ok=True, action="click", code=code, verified=True)
    assert json.loads(_text_response(confirmed))["verdict"]["decision"] == "done"


@pytest.mark.parametrize(("code", "reason", "decision"), [
    ("element_bounds_unavailable", "point_owned_by_another_element", "verify_fresh_state"),  # Linux
    ("element_not_visible", None, "verify_fresh_state"),  # Windows
    ("element_bounds_unavailable", "menu_closed", "escalate"),  # no bounds: a pixel click can still work
])
def test_refusal_over_a_covered_point_asks_for_a_new_view(code, reason, decision):
    from tools.computer_use.tool import _step_stops, _text_response

    refused = {"data": "No click was sent.", "isError": True, "structuredContent": {
        "code": code, "effect": "none", **({"reason": reason} if reason else {})}}
    payload = json.loads(_text_response(_make_backend(_FakeSession(refused)).click(element=3)))
    assert payload["code"] == code and payload["message"] == "No click was sent."
    assert payload["verdict"]["decision"] == decision
    assert _step_stops(payload)


def test_text_response_surfaces_fields_additively():
    from tools.computer_use.backend import ActionResult
    from tools.computer_use.tool import _text_response

    # Full verdict → all fields present.
    r = ActionResult(ok=True, action="click", effect="suspected_noop",
                     escalation={"recommended": "foreground"}, code="background_unavailable",
                     path="ax", verified=False)
    payload = json.loads(_text_response(r))
    assert payload["effect"] == "suspected_noop"
    assert payload["escalation"] == {"recommended": "foreground"}
    assert payload["code"] == "background_unavailable"
    assert payload["verified"] is False

    # Bare transport success still requires fresh verification, without None noise.
    r2 = ActionResult(ok=True, action="click")
    payload2 = json.loads(_text_response(r2))
    assert payload2["ok"] is True
    assert payload2["action"] == "click"
    # Verdict routes to fresh verification; a human hint may accompany the
    # decision (contract is the decision, not the exact dict shape).
    assert payload2["verdict"]["decision"] == "verify_fresh_state"
    for k in ("effect", "escalation", "code", "verified", "path", "degraded", "delivery_mode"):
        assert k not in payload2


# ---------------------------------------------------------------------------
# Phase B — delivery_mode threading + capability gating
# ---------------------------------------------------------------------------

def test_background_is_default_no_flag_sent():
    out = {"isError": False, "data": {}, "structuredContent": {"effect": "confirmed"}}
    sess = _FakeSession(out)
    be = _make_backend(sess)
    be.click(element=1)  # no delivery_mode
    assert "delivery_mode" not in sess.last_args


def test_foreground_sent_when_schema_property_present():
    out = {"isError": False, "data": {}, "structuredContent": {"effect": "unverifiable"}}
    sess = _FakeSession(out, input_properties={"click": {"delivery_mode"}})
    be = _make_backend(sess)
    # Coordinates: an element index this capture-less backend never observed is refused (element_tokens tests).
    res = be.click(x=10, y=20, delivery_mode="foreground", bring_to_front=True)
    assert [name for name, _ in sess.calls] == ["bring_to_front", "click"]
    assert sess.calls[0][1] == {"pid": 4242, "window_id": 7}
    assert sess.last_args.get("delivery_mode") == "foreground"
    assert "bring_to_front" not in sess.last_args
    assert res.delivery_mode == "foreground"


def test_foreground_refused_on_old_driver():
    """A live action schema lacking the property must NOT silently downgrade — it
    returns a structured foreground_unsupported result."""
    out = {"isError": False, "data": {}, "structuredContent": {}}
    sess = _FakeSession(out)
    be = _make_backend(sess)
    res = be.click(element=1, delivery_mode="foreground")
    assert res.ok is False
    assert res.code == "foreground_unsupported"
    # crucially: no tool call was made with a silent background downgrade
    assert sess.calls == []


def test_dispatcher_threads_delivery_mode_to_backend():
    """End-to-end through the tool dispatcher with the noop backend."""
    from tools.computer_use import tool as cu
    with patch.object(cu, "_new_backend", lambda mode: NoopBackend()):
        reset_backend()
        be = cu._get_backend()
        cu.handle_computer_use({"action": "click", "element": 5,
                                "delivery_mode": "foreground"})
        # noop records kwargs; find the click call
        clicks = [kw for (name, kw) in be.calls if name == "click"]  # type: ignore[attr-defined]
        assert clicks and clicks[-1].get("delivery_mode") == "foreground"


def test_call_tool_restarts_a_dead_session(monkeypatch):
    """call_tool on a session whose lifecycle died (_started False) must
    call start() to rebuild it, not raise 'not started' or hang."""
    from tools.computer_use.cua_backend_session import _CuaDriverSession

    sess = _CuaDriverSession.__new__(_CuaDriverSession)
    sess._started = False           # dead session
    started = {"count": 0}

    def fake_start():
        started["count"] += 1
        sess._started = True
        sess._session = object()

    sess.start = fake_start  # type: ignore[method-assign]
    sess._require_started = lambda: None  # type: ignore[method-assign]

    # Stub the transport so we only exercise the re-entry guard.
    class _Bridge:
        def run(self, coro, timeout=None):
            try:
                coro.close()
            except Exception:
                pass
            return {"isError": False, "data": {}, "structuredContent": {}}
    sess._bridge = _Bridge()
    sess._is_transient_daemon_error = lambda e: False  # type: ignore[method-assign]
    sess._is_closed_session_error = lambda e: False    # type: ignore[method-assign]

    async def _fake_call(name, args):  # never actually awaited to completion
        return {}
    sess._call_tool_async = _fake_call  # type: ignore[method-assign]

    sess.call_tool("click", {"pid": 1})
    assert started["count"] == 1, "dead session should have been restarted once"


@pytest.mark.parametrize("display, asked, used", [
    (":21", None, "foreground"),
    (":21", "background", "background"),
    ("", None, None),
])
def test_input_on_the_bots_own_screen_is_foreground_unless_asked(monkeypatch, display, asked, used):
    from bots.desktop import runtime
    from tools.computer_use import tool as cu

    monkeypatch.setattr(runtime, "published_env", lambda: {"DISPLAY": display} if display else {})
    backend = NoopBackend()
    with patch.object(cu, "_new_backend", return_value=backend):
        cu.handle_computer_use({"action": "click", "coordinate": [5, 5], **({"delivery_mode": asked} if asked else {})})
    assert [kw["delivery_mode"] for name, kw in backend.calls if name == "click"] == [used]


def test_element_bounds_are_the_pixels_a_coordinate_click_takes():
    from tools.computer_use.cua_backend_parse import _parse_elements_from_structured
    from tools.computer_use.tool import _element_to_dict

    def control(index, **frames):
        return {"element_index": index, "role": "button", "label": "x", **frames}

    screen = {"x": 106, "y": 271, "w": 40, "h": 20}
    local = {"x": 100, "y": 200, "w": 40, "h": 20}
    below = {"x": 100, "y": 900, "w": 40, "h": 20}
    placed = _parse_elements_from_structured(
        [control(0, frame=screen, screenshot_frame=local), control(1, frame=screen, screenshot_frame=below),
         control(2, frame=screen)], (800, 480))
    assert [_element_to_dict(e)["bounds"] for e in placed] == [[100, 200, 40, 20], None, None]
    assert _parse_elements_from_structured([control(0, frame=screen)])[0].bounds == (106, 271, 40, 20)
