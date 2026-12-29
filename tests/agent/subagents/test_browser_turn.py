"""Jobs with browser tools run side by side; only their use of the bot's one browser takes turns."""

import json
import threading
import time
from types import SimpleNamespace

import pytest

from agent.subagents import background, browser_turn
from agent.subagents.batch import _dispatch_background
from agent.subagents.registry import _list_payload, _register_subagent, _unregister_subagent
from terminal_backends.process_registry import process_registry
from tests.tools.test_delegate_background_defaults import _batch, _Child
from tests.waiting import wait_until

TOOLS = {"browser_navigate", "execute_code", "terminal"}


def _call(name, /, **arguments):
    return SimpleNamespace(function=SimpleNamespace(name=name, arguments=json.dumps(arguments)))


NAVIGATE = _call("browser_navigate", url="https://example.com")


class _Browsing(_Child):
    """A subagent that thinks, makes one round of tool calls, and works on until the test ends it."""

    def __init__(self, name, call=NAVIGATE, **kw):
        super().__init__(TOOLS, **kw)
        self._subagent_id, self.call, self.touched = name, call, 0
        self.running, self.browsing, self.end = threading.Event(), threading.Event(), threading.Event()

    def _touch_activity(self, desc):
        self.touched += 1

    def get_activity_summary(self):
        return {"api_call_count": 1, "current_tool": None, "last_activity_ts": self.touched}

    def interrupt(self, *_a, **_kw):
        self._interrupt_requested = True
        self.end.set()

    hard_interrupt = interrupt

    def work(self):
        self.running.set()
        browser_turn.wait_for_browser(self, [self.call])
        if not self._interrupt_requested:
            self.browsing.set()
            while not self.end.wait(0.02):
                self._touch_activity("working")


@pytest.fixture
def jobs(monkeypatch, tmp_path):
    def run(task_index, goal, child=None, **_kw):
        child.work()
        return {"task_index": task_index, "status": "interrupted" if child._interrupt_requested else "completed",
                "summary": goal, "api_calls": 1, "duration_seconds": 0.1, "model": "m", "exit_reason": "completed"}

    monkeypatch.setattr("agent.subagents.spawn._run_single_child", run)
    monkeypatch.setattr(browser_turn, "_POLL_SECONDS", 0.05)
    background._reset_for_tests()
    started = []

    def start(*children, home=tmp_path / "bot-a"):
        started.extend(children)
        out = json.loads(_dispatch_background(_batch(list(children), live_home=home)))
        for child in children:
            assert child.running.wait(5), "a job with browser tools must run beside the others"
        return out

    yield start
    for child in started:
        child.end.set()
    wait_until(lambda: not background.active_count(), what="jobs to end")
    background._reset_for_tests()
    while not process_registry.completion_queue.empty():
        process_registry.completion_queue.get_nowait()


def test_ten_jobs_with_browser_tools_run_at_once_and_take_turns_on_the_browser(jobs):
    children = [_Browsing(f"sa-{n}") for n in range(10)]
    for child in children:
        jobs(child)
    for left in range(10, 0, -1):
        wait_until(lambda: any(c.browsing.is_set() for c in children), what="one job to get the browser")
        using = [c for c in children if c.browsing.is_set()]
        assert len(using) == 1
        assert sum(browser_turn.waits_for_browser(c) for c in children) <= left - 1
        using[0].end.set()
        children.remove(using[0])
    assert children == []


def test_waiting_for_the_browser_is_no_stall(jobs, monkeypatch):
    monkeypatch.setattr(background, "_STALE_CHECK_INTERVAL", 0.05)
    monkeypatch.setattr(background, "_STALE_IDLE_SECONDS", 0.4)
    monkeypatch.setattr(background, "_STALL_GRACE_SECONDS", 0.2)
    holder, waiting = _Browsing("sa-holder"), _Browsing("sa-waiting")
    jobs(holder)
    assert holder.browsing.wait(5)
    jobs(waiting)
    past_the_limit = time.monotonic() + 1.2
    wait_until(lambda: time.monotonic() > past_the_limit, what="three stall limits to pass")
    assert not waiting.browsing.is_set() and not waiting._interrupt_requested
    holder.end.set()
    assert waiting.browsing.wait(5)
    waiting.end.set()
    results = [process_registry.completion_queue.get(timeout=5)["results"][0]["status"] for _ in range(2)]
    assert results == ["completed", "completed"]


def test_a_job_that_never_browses_leaves_the_browser_free(jobs):
    coder, browsing = _Browsing("sa-coder", _call("terminal", command="ls")), _Browsing("sa-browsing")
    jobs(coder)
    assert coder.browsing.wait(5)
    jobs(browsing)
    assert browsing.browsing.wait(5)


@pytest.mark.parametrize("call", [
    _call("execute_code", code="from hermes_tools import browser_navigate"),
    _call("tool_call", name="browser_navigate", arguments={}), _call("computer_use", action="screenshot")])
def test_the_browser_behind_another_tool_takes_its_turn_too(jobs, call):
    holder, other = _Browsing("sa-holder"), _Browsing("sa-other", call)
    jobs(holder)
    assert holder.browsing.wait(5)
    jobs(other)
    wait_until(lambda: browser_turn.waits_for_browser(other), what="the other job to wait")


def test_another_bot_has_its_own_browser(jobs, tmp_path):
    here, there = _Browsing("sa-here"), _Browsing("sa-there")
    jobs(here)
    jobs(there, home=tmp_path / "bot-b")
    assert here.browsing.wait(5) and there.browsing.wait(5)


def test_a_job_stopped_while_it_waits_never_gets_the_browser(jobs):
    holder, stopped, last = _Browsing("sa-holder"), _Browsing("sa-stopped"), _Browsing("sa-last")
    jobs(holder)
    assert holder.browsing.wait(5)
    jobs(stopped)
    stopped.interrupt()
    assert process_registry.completion_queue.get(timeout=5)["results"][0]["status"] == "interrupted"
    holder.end.set()
    jobs(last)
    assert last.browsing.wait(5) and not stopped.browsing.is_set()


def test_a_worker_its_job_gave_up_on_cannot_keep_the_browser(jobs):
    late, next_job = _Browsing("sa-late"), _Browsing("sa-next")
    late.end.set()
    jobs(late)
    process_registry.completion_queue.get(timeout=5)
    browser_turn.wait_for_browser(late, [NAVIGATE])
    jobs(next_job)
    assert next_job.browsing.wait(5)


def test_a_subagent_lends_the_browser_to_its_own_subagent(jobs):
    holder, nested, other = _Browsing("sa-holder"), _Browsing("sa-nested"), _Browsing("sa-other")
    jobs(holder)
    assert holder.browsing.wait(5)
    jobs(other)
    nested._delegate_parent_ref = lambda: holder
    jobs(nested)
    assert nested.browsing.wait(5) and not other.browsing.is_set()


def test_the_list_says_which_job_waits_for_the_browser(jobs):
    holder, waiting = _Browsing("sa-holder"), _Browsing("sa-waiting")
    parent = SimpleNamespace(session_id="parent")
    for child in (holder, waiting):
        _register_subagent({"subagent_id": child._subagent_id, "agent": child, "status": "running",
                            "owner_agent_session_id": "parent"})
    try:
        jobs(holder)
        assert holder.browsing.wait(5)
        jobs(waiting)
        wait_until(lambda: browser_turn.waits_for_browser(waiting), what="the second job to wait")
        rows = {row["subagent_id"]: row.get("waiting_for") for row in _list_payload(parent)["subagents"]}
        assert rows == {"sa-holder": None, "sa-waiting": "browser"}
    finally:
        for child in (holder, waiting):
            _unregister_subagent(child._subagent_id)
