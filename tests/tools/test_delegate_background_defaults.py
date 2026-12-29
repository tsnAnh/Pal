"""A bot's long work runs as a few parallel background subagents: ten at a time, and a
failed subagent named once, in the result message."""

from __future__ import annotations

import json
import queue
import threading
import time
from types import SimpleNamespace

import pytest

from gateway.session_context import set_session_vars
from agent.subagents import background as async_delegation
from agent.subagents.config import _get_max_concurrent_children, _get_max_running_jobs
from agent.subagents.batch import _Batch, _dispatch_background, _execute_and_aggregate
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
    cap = _get_max_running_jobs()
    return [_admit(release, cap)["state"] for _ in range(cap + 1)]


def test_default_cap_runs_ten_background_jobs_and_the_eleventh_waits(home):
    release = threading.Event()
    try:
        assert _get_max_concurrent_children() == 4
        assert _fill_and_overflow(release) == ["running"] * 10 + ["waiting"]
    finally:
        release.set()


def test_a_bots_own_max_concurrent_children_stays_its_cap(home):
    (home / "config.yaml").write_text("delegation:\n  max_concurrent_children: 2\n", encoding="utf-8")
    release = threading.Event()
    try:
        assert _fill_and_overflow(release) == ["running"] * 2 + ["waiting"]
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


def test_jobs_with_browser_tools_run_together_and_none_is_stopped_as_stalled(home, monkeypatch):
    monkeypatch.setattr(async_delegation, "_STALE_CHECK_INTERVAL", 0.03)
    monkeypatch.setattr(async_delegation, "_STALE_IDLE_SECONDS", 0.4)
    monkeypatch.setattr(async_delegation, "_STALL_GRACE_SECONDS", 0.2)
    at_once, most_at_once, lock = [], [], threading.Lock()

    def run(task_index, goal, child=None, **_kw):
        with lock:
            at_once.append(child)
            most_at_once.append(len(at_once))
        until = time.monotonic() + 1.2
        while time.monotonic() < until and not child._interrupt_requested:
            child.steps += 1
            child.pause.wait(0.02)
        with lock:
            at_once.remove(child)
        return {"task_index": task_index, "status": "completed", "summary": goal, "api_calls": 1,
                "duration_seconds": 1.2, "model": "m", "exit_reason": "completed"}

    monkeypatch.setattr("agent.subagents.spawn._run_single_child", run)
    children = [_Child({"browser_navigate"}) for _ in range(3)]
    for child in children:
        child.steps, child.pause = 0, threading.Event()
        child.get_activity_summary = lambda child=child: {"api_call_count": child.steps}
        assert json.loads(_dispatch_background(_batch([child], live_home=home)))["state"] == "running"
    reports = [process_registry.completion_queue.get(timeout=10) for _ in children]
    assert [r["status"] for report in reports for r in report["results"]] == ["completed"] * 3
    assert max(most_at_once) == 3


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
