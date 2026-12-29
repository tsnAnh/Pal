"""Puts background jobs that waited in line when the gateway stopped back in line, at their old place.

A waiting job lives in the profile's delegation ledger as a ``queued`` row with what its subagents are built from.
The auto-resume watcher calls this per served profile; the row's dead owner is what marks it as left behind."""

from __future__ import annotations

import contextvars
import logging
import time
from typing import Any, Optional

from agent.subagents.background import _owner_liveness, fail_waiting_row
from agent.subagents.continuation import continue_subagent
from agent.subagents.registry import is_spawn_paused
from agent.subagents.spawn import delegate_task
from agent.subagents.waiting import LinePlace
from gateway.run_auto_resume import act_as_parent, start_on_route
from persistence.authority.coordination import DELEGATION_REPLAY_MAX_AGE_SECONDS
from persistence.authority.owner_stamp import RecordedOwner
from persistence_assembly import open_persistence_reader, profile_scope

logger = logging.getLogger(__name__)


def _left_behind() -> list[Any]:
    alive = _owner_liveness()
    if alive is None:
        return []
    with open_persistence_reader(profile_scope().profile_dir) as reader:
        rows = reader.coordination.list_inflight_delegations()
    oldest = time.time() - DELEGATION_REPLAY_MAX_AGE_SECONDS  # an older one is reported as never started
    return [row for row in rows if row.state == "queued" and row.task.get("respawn") and row.dispatched_at > oldest
            and not alive(row.owner_pid, row.owner_started_at)]


def _put_back(runner: Any, row: Any) -> Optional[str]:
    """None once the job is back in line (or runs), else why it cannot start."""
    from tools.terminal_tool import record_session_cwd
    spec = row.task["respawn"]
    place = LinePlace(row.delegation_id, row.dispatched_at, RecordedOwner(row.owner_pid, row.owner_started_at),
                      tuple(spec.get("rebuild") or ()))
    unit = {"task": row.task, "origin_session": row.origin_session, "origin_session_id": row.origin_session_id,
            "origin_ui_session_id": row.origin_ui_session_id, "parent_session_id": row.parent_session_id}
    record = {"subagent_id": row.delegation_id, "toolsets": place.rebuild[0]["toolsets"] if place.rebuild else None}

    def act(parent: Any) -> str:
        if spec.get("cwd"):  # the subagents start where the conversation's own terminal was
            parent._current_task_id = row.delegation_id
            record_session_cwd(row.delegation_id, spec["cwd"])
        if "tasks" not in spec:
            return continue_subagent(spec["subagent_id"], spec["message"], parent, background=True, place=place)
        return delegate_task(tasks=spec["tasks"], context=spec.get("context"), background=True, parent_agent=parent,
                             place=place)
    return start_on_route(unit, lambda db, route: act_as_parent(runner, db, record, unit, route, act))


def restore_waiting_jobs(runner: Any) -> None:
    """One pass over the bound profile, first asked first. A job that cannot come back reports that once."""
    if is_spawn_paused():
        return
    for row in _left_behind():
        try:
            error = contextvars.copy_context().run(_put_back, runner, row)
        except Exception as exc:  # health: allow BLE001 -- one broken job must not hold the line behind it
            logger.warning("waiting job %s could not be put back in line", row.delegation_id, exc_info=True)
            error = f"{type(exc).__name__}: {exc}"
        if error:
            fail_waiting_row(row, f"This job was waiting in line when Hermes restarted and could not start again: {error}")
        else:
            logger.info("waiting job %s is back in line after a restart", row.delegation_id)
