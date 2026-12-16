"""A bot's long work runs as a few parallel background subagents: four at a time, one browser per profile, and a
failed subagent named once, in the result message."""

from __future__ import annotations

import queue
import threading
import time
from types import SimpleNamespace

import pytest

from gateway.session_context import set_session_vars
from agent.subagents import background as async_delegation
from agent.subagents.config import _get_max_async_children, _get_max_concurrent_children
from tools.delegate_tool_dispatch import _Batch, _execute_and_aggregate
from tests.waiting import wait_until
from terminal_backends.process_registry import process_registry


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    monkeypatch.delenv("HERMES_IGNORE_USER_CONFIG", raising=False)
    monkeypatch.delenv("DELEGATION_MAX_CONCURRENT_CHILDREN", raising=False)
    async_delegation._reset_for_tests()
    monkeypatch.setattr(process_registry, "completion_queue", queue.Queue())
    yield tmp_path
    if async_delegation._executor is not None:
        async_delegation._executor.shutdown(wait=True)
    async_delegation._reset_for_tests()


def _admit(release: threading.Event, cap: int) -> dict:
    return async_delegation.dispatch_async_delegation(
        goal="long work", context=None, toolsets=None, role="leaf", model="m", session_key="chat",
        runner=lambda: (release.wait(30), {"status": "completed", "summary": "ok"})[1], max_async_children=cap)


def _fill_and_overflow(release: threading.Event) -> list[str]:
    cap = _get_max_async_children()
    return [_admit(release, cap)["status"] for _ in range(cap + 1)]


def test_default_cap_admits_four_background_dispatches_and_rejects_the_fifth(home):
    release = threading.Event()
    try:
        assert _get_max_concurrent_children() == 4
        assert _fill_and_overflow(release) == ["dispatched"] * 4 + ["rejected"]
    finally:
        release.set()


def test_the_cap_is_the_configured_max_concurrent_children(home):
    (home / "config.yaml").write_text("delegation:\n  max_concurrent_children: 2\n", encoding="utf-8")
    release = threading.Event()
    try:
        assert _fill_and_overflow(release) == ["dispatched"] * 2 + ["rejected"]
    finally:
        release.set()


class _Child:
    def __init__(self, tools, home=None):
        self.valid_tool_names = set(tools)
        self._delegate_profile_home = home
        self._interrupt_requested = False
        self._subagent_id = None
        self.model = "m"
        self._delegate_role = "leaf"


def _batch(children, *, live_home=None, unit_id=None):
    tasks = [{"goal": f"task {i}"} for i in range(len(children))]
    return _Batch(
        task_list=tasks, children=[(i, tasks[i], c) for i, c in enumerate(children)],
        parent_agent=SimpleNamespace(_interrupt_requested=False, _delegate_depth=0, _active_children=[],
                                     _active_children_lock=threading.Lock(), session_id="parent"),
        creds={"model": "m"}, context=None, top_role="leaf", max_children=len(children), live_deleg_id=None,
        live_writers=[], live_paths=[], origin_wake_sid="", origin_ui_session_id="", origin_owner_transport=None,
        origin_owner_session_record=None, origin_session_history_delivery=False, overall_start=time.monotonic(),
        live_home=live_home, unit_id=unit_id)


@pytest.fixture
def timeline(monkeypatch):
    """Browser children hold until a non-browser child has run beside them (and, for the same profile, until a
    sibling had its chance to start); ``max_browsers`` is the most browser children ever running at once."""
    import agent.subagents.spawn as dt

    state = SimpleNamespace(started=[], browsers=0, max_browsers=0, other_ran=threading.Event(), lock=threading.Lock(),
                            hold=None, expect_overlap=False)

    def run(task_index, goal, child=None, parent_agent=None, **kw):
        browser = "browser_navigate" in child.valid_tool_names
        with state.lock:
            state.started.append(task_index)
            if browser:
                state.browsers += 1
                state.max_browsers = max(state.max_browsers, state.browsers)
        try:
            if not browser:
                wait_until(lambda: state.browsers >= 1, timeout=5)
                state.other_ran.set()
            elif state.hold is not None:
                state.hold.wait(10)
            elif state.expect_overlap:
                wait_until(lambda: state.max_browsers >= 2, timeout=5)
            else:
                assert state.other_ran.wait(5)
                try:
                    wait_until(lambda: state.max_browsers >= 2, timeout=0.3)
                except AssertionError:
                    pass
        finally:
            if browser:
                with state.lock:
                    state.browsers -= 1
        return {"task_index": task_index, "status": "completed", "summary": goal, "api_calls": 1,
                "duration_seconds": 0.1, "model": "m", "exit_reason": "completed"}

    monkeypatch.setattr(dt, "_run_single_child", run)
    return state


def test_browser_children_of_one_profile_run_one_at_a_time_beside_other_children(timeline, tmp_path):
    browser = {"browser_navigate", "terminal"}
    children = [_Child(browser), _Child(browser), _Child({"terminal"})]
    result = _execute_and_aggregate(_batch(children, live_home=tmp_path / "bot-a"))
    assert [r["status"] for r in result["results"]] == ["completed"] * 3
    assert timeline.max_browsers == 1
    assert timeline.other_ran.is_set()


def test_a_different_profile_is_not_blocked_by_another_profiles_browser(timeline, tmp_path):
    timeline.expect_overlap = True
    children = [_Child({"browser_navigate"}, home=tmp_path / "bot-a"), _Child({"browser_navigate"}, home=tmp_path / "bot-b")]
    _execute_and_aggregate(_batch(children))
    assert timeline.max_browsers == 2


def test_a_child_stopped_while_waiting_for_the_browser_never_starts(timeline, tmp_path):
    children = [_Child({"browser_navigate"}), _Child({"browser_navigate"})]
    timeline.hold = threading.Event()

    def stop_both_then_release():
        wait_until(lambda: len(timeline.started) >= 1, timeout=5)
        for child in children:
            child._interrupt_requested = True
        timeline.hold.set()

    threading.Thread(target=stop_both_then_release).start()
    result = _execute_and_aggregate(_batch(children, live_home=tmp_path / "bot-a"))
    assert sorted(r["status"] for r in result["results"]) == ["completed", "interrupted"]
    assert len(timeline.started) == 1


@pytest.fixture
def failing_unit(monkeypatch, tmp_path):
    import agent.subagents.spawn as dt
    from agent.subagents import background as ad

    sibling_may_finish = threading.Event()
    notices = []

    def run(task_index, goal, child=None, parent_agent=None, **kw):
        if task_index == 1:
            sibling_may_finish.wait(10)
            return {"task_index": 1, "status": "completed", "summary": "ok", "api_calls": 1,
                    "duration_seconds": 0.1, "model": "m", "exit_reason": "completed"}
        return {"task_index": 0, "status": "failed", "error": "boom", "api_calls": 1, "duration_seconds": 0.1,
                "model": "m", "exit_reason": "error"}

    monkeypatch.setattr(dt, "_run_single_child", run)
    monkeypatch.setattr(ad, "push_task_failure_notice", lambda *a, **k: notices.append(a))

    def run_unit():
        batch = _batch([_Child({"terminal"}), _Child({"terminal"})], live_home=tmp_path, unit_id="unit-1")
        threading.Timer(0.8, sibling_may_finish.set).start()
        return _execute_and_aggregate(batch, honor_parent_interrupt=False), notices

    return run_unit


@pytest.fixture(autouse=True)
def _clean_session_context():
    import gateway.session_context as sc
    yield
    for var in sc._VAR_MAP.values():
        var.set(sc._UNSET)


def test_a_failed_subagent_is_reported_once_in_a_messaging_chat(failing_unit):
    set_session_vars(platform="telegram", chat_id="c1", session_key="agent:main:telegram:dm:c1", session_id="s")
    result, notices = failing_unit()
    assert notices == []
    assert [r["status"] for r in result["results"]] == ["failed", "completed"]


def test_a_failed_subagent_still_warns_early_outside_messaging_chats(failing_unit):
    set_session_vars(platform="cli", session_id="s")
    _, notices = failing_unit()
    assert len(notices) == 1
