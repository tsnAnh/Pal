"""Jobs still in line when the gateway stops start after the next start, in their old order, once."""

import contextlib
import json
from unittest.mock import patch

import pytest

from agent.subagents import background
from agent.subagents.spawn import delegate_task
from gateway.run_auto_resume import tick_profiles
from gateway.run_job_line import restore_waiting_jobs
from tests.agent.subagents import test_job_line as job_line
from tests.tools.test_delegate_auto_resume_route import KEY, _runner
from tests.tools.test_delegate_continue import _parent
from tests.waiting import wait_until

_clean, model = job_line._clean, job_line.model
_goal, _reports, _set_config = job_line._goal, job_line._reports, job_line._set_config


@pytest.fixture(autouse=True)
def _gateway_owns_the_profile():
    from gateway.runtime_ownership import process_ownership
    from hermes_constants import get_hermes_home
    process_ownership.reserve([get_hermes_home()])


@contextlib.contextmanager
def _in_chat(parent):
    from gateway.session_context import clear_session_vars, set_session_vars
    tokens = set_session_vars(platform="telegram", chat_id="42", chat_type="dm", session_key=KEY,
                              session_id=parent.session_id)
    try:
        yield
    finally:
        clear_session_vars(tokens)


def _ask(model, parent, n):
    model.gate(_goal(n))
    with _in_chat(parent):
        return json.loads(delegate_task(tasks=[{"goal": _goal(n), "context": f"brief {n}"}], background=True,
                                        parent_agent=parent))


@contextlib.contextmanager
def _after_a_restart(model):
    """The old process is gone (its registry is empty, its pid is dead); the next one can build stand-in parents."""
    background.interrupt_all("gateway shutdown", resumable=True)
    background._reset_for_tests()

    def build(**kw):
        return _parent(kw["session_id"], db=kw["session_db"]) if kw.get("platform") == "gateway" else model(**kw)
    alive = background._owner_liveness()
    with patch("run_agent.AIAgent", side_effect=build), \
            patch("gateway.run_job_line._owner_liveness", lambda: lambda pid, started: pid not in dead and alive(pid, started)):
        import os
        dead = {os.getpid()}
        yield dead


def test_the_line_survives_a_restart_in_order_and_starts_by_itself(model):
    _set_config(max_running_jobs=1)
    parent = _parent()
    _ask(model, parent, 0)
    first, second = _ask(model, parent, 1), _ask(model, parent, 2)
    with _in_chat(parent):
        steered = json.loads(delegate_task(action="steer", subagent_id=second["subagent_ids"][0],
                                           message="use the blue paint", parent_agent=parent))
    assert steered["status"] == "added_to_task"
    with _after_a_restart(model):
        restore_waiting_jobs(_runner())
        wait_until(lambda: _goal(1) in model.started(), what="the first waiting job to start")
        assert background.place_in_line(second["delegation_id"]) == 1
        for n in (0, 1, 2):
            model.end(_goal(n))
        wait_until(lambda: not background.active_count() and len(model.running) == 3, what="the line to empty")
    by_job = {evt["delegation_id"]: evt for evt in _reports() if evt["status"] == "completed"}
    assert {first["delegation_id"], second["delegation_id"]} <= by_job.keys()
    assert all(by_job[a["delegation_id"]]["session_key"] == KEY for a in (first, second))
    assert model.started() == [_goal(0), _goal(1), _goal(2)]
    last = dict(model.running)[_goal(2)]
    assert "brief 2" in last and "use the blue paint" in last


def test_the_gateway_watcher_restores_the_line(model):
    _set_config(max_running_jobs=1)
    parent = _parent()
    _ask(model, parent, 0)
    _ask(model, parent, 1)
    with _after_a_restart(model):
        tick_profiles(_runner())
        wait_until(lambda: _goal(1) in model.started(), what="the waiting job to start")


def test_a_waiting_job_that_cannot_come_back_says_so_once(model):
    _set_config(max_running_jobs=1)
    parent = _parent()
    _ask(model, parent, 0)
    lost = _ask(model, parent, 1)
    with _after_a_restart(model):
        with patch("gateway.run_auto_resume._stand_in_parent", side_effect=RuntimeError("no credentials")):
            restore_waiting_jobs(_runner())
            restore_waiting_jobs(_runner())
        reports = [evt for evt in _reports() if evt["delegation_id"] == lost["delegation_id"]]
    assert len(reports) == 1 and reports[0]["status"] == "error" and "waiting in line" in reports[0]["error"]
    assert _goal(1) not in model.started()


def test_a_closed_conversation_leaves_nothing_in_line_for_the_next_start(model):
    _set_config(max_running_jobs=1)
    parent = _parent()
    _ask(model, parent, 0)
    _ask(model, parent, 1)
    with _after_a_restart(model):
        background.interrupt_for_session(session_key=KEY, reason="user_reset")
        restore_waiting_jobs(_runner())
        assert background.place_in_line(_goal(1)) is None and not background.waiting_units()
    assert _goal(1) not in model.started()


def test_a_pending_restart_is_not_held_up_by_jobs_that_survive_it(model):
    from gateway.restart_when_idle import delegation_units
    _set_config(max_running_jobs=1)
    parent = _parent()
    _ask(model, parent, 0)
    waiting = _ask(model, parent, 1)
    background.hold_line(True)
    assert len(delegation_units(0)) == 1
    model.end(_goal(0))
    wait_until(lambda: not background.active_count(), what="the running job to end")
    assert delegation_units(0) == [] and background.place_in_line(waiting["delegation_id"]) == 1
    background.hold_line(False)
    wait_until(lambda: _goal(1) in model.started(), what="the line to move again")
