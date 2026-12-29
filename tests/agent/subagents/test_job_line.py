"""A bot runs up to its limit of background jobs; the rest wait first in, first out, and start by themselves."""

import json
import threading
from unittest.mock import patch

import pytest

from agent.subagents import background
from agent.subagents.spawn import delegate_task
from terminal_backends.process_registry import process_registry
from tests.tools.test_delegate_continue import _parent, _ScriptedModel
from tests.waiting import wait_until


class _HeldModel(_ScriptedModel):
    """Every subagent runs until the test lets the goal it was given end."""

    def __init__(self):
        super().__init__()
        self.running, self.gates, self.lock = [], {}, threading.Lock()

    def gate(self, goal):
        with self.lock:
            return self.gates.setdefault(goal, threading.Event())

    def end(self, goal):
        self.gate(goal).set()

    def __call__(self, **kw):
        child = super().__call__(**kw)
        finish = child.run_conversation.side_effect

        def run_conversation(user_message, **rest):
            goal = next(g for g in [*self.gates] if g in user_message)
            self.running.append((goal, user_message))
            assert self.gates[goal].wait(30)
            return finish(user_message, **rest)
        child.run_conversation.side_effect = run_conversation
        return child

    def started(self):
        return [goal for goal, _ in self.running]


@pytest.fixture(autouse=True)
def _clean():
    def drain():
        while not process_registry.completion_queue.empty():
            process_registry.completion_queue.get_nowait()
    background._reset_for_tests()
    drain()
    yield
    background._reset_for_tests()
    drain()


@pytest.fixture
def model(monkeypatch):
    held = _HeldModel()
    monkeypatch.setattr(background, "_LINE_POLL_SECONDS", 0.05)
    with patch("run_agent.AIAgent", side_effect=held):
        yield held
        for gate in held.gates.values():
            gate.set()
        wait_until(lambda: not background.active_count(), what="jobs to end")


def _goal(n):
    return f"made-up errand number {n:02d}"


def _ask(model, parent, n):
    model.gate(_goal(n))
    return json.loads(delegate_task(tasks=[{"goal": _goal(n)}], background=True, parent_agent=parent))


def _control(parent, action, **kw):
    return json.loads(delegate_task(action=action, parent_agent=parent, **kw))


def _reports():
    events = []
    while not process_registry.completion_queue.empty():
        events.append(process_registry.completion_queue.get_nowait())
    return events


def _set_config(**delegation):
    from hermes_constants import get_hermes_home
    (get_hermes_home() / "config.yaml").write_text(json.dumps({"delegation": delegation}))


def test_the_eleventh_job_waits_and_starts_by_itself(model):
    chats = [_parent("chat-a"), _parent("chat-b")]
    asked = [_ask(model, chats[n % 2], n) for n in range(12)]
    assert [a["state"] for a in asked] == ["running"] * 10 + ["waiting"] * 2
    assert [a.get("place_in_line") for a in asked[10:]] == [1, 2]
    wait_until(lambda: len(model.started()) == 10, what="ten jobs to run")
    model.end(_goal(3))
    wait_until(lambda: _goal(10) in model.started(), what="job 11 to start")
    assert _goal(11) not in model.started() and background.active_count() == 10
    assert background.place_in_line(asked[11]["delegation_id"]) == 1


def test_each_job_reports_once_on_its_own(model):
    parent = _parent()
    model.gate(_goal(1)), model.gate(_goal(2))
    out = json.loads(delegate_task(tasks=[{"goal": _goal(1)}, {"goal": _goal(2)}], background=True, parent_agent=parent))
    assert [unit["state"] for unit in out["units"]] == ["running", "running"]
    model.end(_goal(2))
    first = wait_until(_reports, what="the first report")
    assert [r["summary"] for evt in first for r in evt["results"]] == [f"done: {_goal(2)}"]
    model.end(_goal(1))
    second = wait_until(_reports, what="the second report")
    assert [r["summary"] for evt in second for r in evt["results"]] == [f"done: {_goal(1)}"]
    assert len(first) == len(second) == 1


def test_a_waiting_job_is_listed_steered_and_stopped(model):
    _set_config(max_running_jobs=1)
    parent = _parent()
    _ask(model, parent, 0)
    steered, stopped = _ask(model, parent, 1), _ask(model, parent, 2)
    waiting = {row["subagent_id"]: row for row in _control(parent, "list")["subagents"] if row["status"] == "waiting"}
    assert [waiting[a["subagent_ids"][0]]["place_in_line"] for a in (steered, stopped)] == [1, 2]

    assert _control(_parent("someone-else"), "list")["count"] == 0
    assert "error" in _control(_parent("someone-else"), "stop", subagent_id=stopped["subagent_ids"][0])

    assert _control(parent, "steer", subagent_id=steered["subagent_ids"][0], message="use the blue paint")["status"] == "added_to_task"
    assert _control(parent, "stop", subagent_id=stopped["subagent_ids"][0])["status"] == "stopped"
    for n in (0, 1):
        model.end(_goal(n))
    wait_until(lambda: not background.active_count() and len(model.running) == 2, what="both jobs to end")
    assert "use the blue paint" in dict(model.running)[_goal(1)]
    assert sorted(evt["delegation_id"] for evt in _reports()) != [] and _goal(2) not in model.started()
    assert background.get_durable_delegation(stopped["delegation_id"])["state"] == "interrupted"


def test_a_closed_conversation_takes_its_waiting_jobs_along(model):
    _set_config(max_running_jobs=1)
    mine, other = _parent("chat-a"), _parent("chat-b")
    _ask(model, other, 0)
    _ask(model, mine, 1)
    assert background.has_live_for_session(parent_session_id="chat-a")
    background.interrupt_for_session(parent_session_id="chat-a", reason="user_reset")
    assert not background.has_live_for_session(parent_session_id="chat-a")
    model.end(_goal(0))
    wait_until(lambda: not background.active_count(), what="the other chat's job to end")
    assert model.started() == [_goal(0)]


def test_short_memory_holds_new_jobs_below_the_limit(model, monkeypatch):
    from agent.subagents import job_line
    free = [0]
    monkeypatch.setattr(job_line, "_available_memory", lambda: free[0])
    parent = _parent()
    assert _ask(model, parent, 0)["state"] == "running"  # one job always runs, or the line would never move
    assert _ask(model, parent, 1)["state"] == "waiting"
    free[0] = job_line.KEEP_FREE_BYTES + 2 * job_line.JOB_MEMORY_BYTES
    wait_until(lambda: _goal(1) in model.started(), what="the job to start once memory is free")
    assert _ask(model, parent, 2)["state"] == "waiting"  # the two young ones have not used their share yet


def test_a_job_that_already_runs_joins_a_full_bot_and_counts(model):
    _set_config(max_running_jobs=2)
    parent, moved = _parent(), threading.Event()
    for n in range(2):
        _ask(model, parent, n)
    assert _ask(model, parent, 2)["state"] == "waiting"
    added = background.add_running_job(
        goal="moved out of a turn", context=None, toolsets=None, role="leaf", model=None, session_key="",
        parent_session_id="parent-sess", runner=lambda: moved.wait(30) and {"status": "completed", "summary": "ok"})
    assert added["state"] == "running" and background.active_count() == 3
    model.end(_goal(0))
    wait_until(lambda: background.active_count() == 2, what="one job to end")
    assert background.place_in_line(json.loads(json.dumps(added))["delegation_id"]) is None
    assert _goal(2) not in model.started()
    moved.set()
    wait_until(lambda: _goal(2) in model.started(), what="the waiting job to start")


@pytest.mark.parametrize("own, limit", [({}, 10), ({"max_concurrent_children": 4}, 4), ({"max_concurrent_children": 6}, 6),
                                        ({"max_concurrent_children": 6, "max_running_jobs": 2}, 2)])
def test_a_bot_keeps_its_own_limit(own, limit):
    from agent.subagents.config import _get_max_running_jobs
    _set_config(**own)
    assert _get_max_running_jobs() == limit


def test_a_job_that_cannot_leave_the_line_on_disk_keeps_its_place(model, monkeypatch):
    _set_config(max_running_jobs=1)
    parent, real, refusals = _parent(), background._start_queued_row, []

    def refuse_once(delegation_id):
        if not refusals:
            refusals.append(delegation_id)
            raise OSError("disk full")
        return real(delegation_id)
    monkeypatch.setattr(background, "_start_queued_row", refuse_once)
    _ask(model, parent, 0)
    _ask(model, parent, 1)
    model.end(_goal(0))
    wait_until(lambda: _goal(1) in model.started(), what="the job to start on the next look")
    assert refusals


def _spawn(parent, goal):
    return json.loads(delegate_task(tasks=[{"goal": goal}], background=True, parent_agent=parent))


def test_a_spawn_that_repeats_a_running_job_is_refused_with_its_id(model):
    parent = _parent()
    first = _ask(model, parent, 1)
    wait_until(lambda: len(model.started()) == 1, what="the job to run")

    again = _spawn(parent, "  Made-up  ERRAND number 01. ")

    assert first["subagent_ids"][0] in again["error"]
    assert _control(parent, "list")["count"] == 1
    model.end(_goal(1))
    wait_until(lambda: not background.active_count(), what="the job to end")
    assert _spawn(parent, _goal(1))["status"] == "dispatched"


def test_a_spawn_that_repeats_a_waiting_job_is_refused_with_its_id(model):
    _set_config(max_running_jobs=1)
    parent = _parent()
    _ask(model, parent, 1)
    waiting = _ask(model, parent, 2)

    again = _spawn(parent, _goal(2))

    assert waiting["subagent_ids"][0] in again["error"]
    assert _control(parent, "list")["count"] == 2


def test_another_chats_job_does_not_block_the_same_goal(model):
    _ask(model, _parent("chat-a"), 1)

    assert _spawn(_parent("chat-b"), _goal(1))["status"] == "dispatched"


def test_the_spawn_answer_lists_running_and_waiting_jobs(model):
    _set_config(max_running_jobs=1)
    parent = _parent()
    first = _ask(model, parent, 1)
    second = _ask(model, parent, 2)

    assert [(j["subagent_id"], j["goal"], j.get("place_in_line")) for j in second["jobs"]] == [
        (first["subagent_ids"][0], _goal(1), None), (second["subagent_ids"][0], _goal(2), 1)]
    assert second["jobs"][1]["status"] == "waiting"
    assert [j["subagent_id"] for j in first["jobs"]] == first["subagent_ids"]
