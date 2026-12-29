from __future__ import annotations

import re
from typing import Any, Optional

from agent.subagents.auto_resume import waiting_on_resume
from agent.subagents.progress import SUBAGENT_FAILURE_STATUSES
from agent.subagents.receipts import mark_shared_workspace
from agent.subagents.redaction import redact_child_value


def _single_crash(error: str, duration: float) -> dict[str, Any]:
    return {"status": "error", "summary": None, "error": error, "api_calls": 0, "duration_seconds": duration}


def _batch_crash(error: str, duration: float) -> dict[str, Any]:
    return {"results": [], "error": error, "total_duration_seconds": duration}


def _batch_status(combined: dict[str, Any]) -> str:
    """Batch status: completed unless every child errored/was interrupted."""
    child_results = combined.get("results") or []
    return "error" if child_results and all(r.get("status") != "completed" for r in child_results) else "completed"


def _unfinished_entry(i: int, status: str, error: Any) -> dict[str, Any]:
    """The stand-in result of task *i* that never reported."""
    return {"task_index": i, "status": status, "summary": None, "error": error}


def _recovered_results(task: dict[str, Any], stored: Any, error: str) -> Optional[list[dict[str, Any]]]:
    """Per-task results for an abandoned unit: recorded children as they finished, the rest ``unknown``."""
    partial = stored if isinstance(stored, dict) else {}
    children = partial.get("results") if partial.get("partial") else None
    if not (task.get("is_batch") and children):
        return None
    recorded = {r["task_index"]: r for r in children if isinstance(r.get("task_index"), int)}
    indexes = task.get("task_indexes") or list(range(len(task.get("goals") or [])))
    results = [recorded.get(i) or _unfinished_entry(i, "unknown", error) for i in indexes]
    mark_shared_workspace(results)
    return results


def _keep_finished_children(record: dict[str, Any], result: Any, status: str) -> Any:
    """A batch unit that stalled or whose runner raised has no per-task results: children that already
    finished (``record_unit_child``) keep theirs, and only the rest take the unit's status."""
    finished = record.get("_finished_children") or {}
    if result.get("results") or not finished:
        return result
    indexes = record.get("task_indexes") or range(len(record.get("goals") or []))
    results = [finished.get(i) or _unfinished_entry(i, status, result.get("error")) for i in indexes]
    mark_shared_workspace(results)  # the unfinished ones may have edited: finished children's checks are not current
    return {**result, "results": results}


# ``cancelled``: a task stopped before it started; its work is undone like a failure's.
_FAILED_TASK_STATES = SUBAGENT_FAILURE_STATUSES | {"stalled", "unknown", "interrupted", "cancelled"}


def _missing_tasks(rows) -> dict[str, set[int]]:
    """Per call: the expected tasks no finished row of *rows* covers."""
    covered: dict[str, set[int]] = {}
    expected: dict[str, set[int]] = {}
    for row in rows:
        call = _call_key(row.delegation_id)
        covered.setdefault(call, set()).update(_task_indexes(row.task, "task_indexes"))
        expected.setdefault(call, set()).update(_task_indexes(row.task, "call_task_indexes"))
    return {call: want - covered[call] for call, want in expected.items() if want - covered[call]}


def _uncut_calls(rows, running: dict[str, set[int]]) -> tuple:
    """The rows of each call that is whole or still ongoing. A call expects the tasks it handed to units
    (``call_task_indexes``; absent: every goal): a refused task never ran and is not expected, and a unit that
    fell back inline records a row of its own (``persist_inline_unit``). A call missing an expected task is
    ongoing when its running units hold every missing task, else truncated (a unit was pruned by the ledger's
    terminal cap or finished outside the read window) and left out whole."""
    missing = _missing_tasks(rows)
    cut = {call for call, gap in missing.items() if not gap <= running.get(call, set())}
    return tuple(row for row in rows if _call_key(row.delegation_id) not in cut)


def _task_indexes(task: dict[str, Any], key: str) -> set[int]:
    """The task indexes a payload names under *key*; absent: every task of the call (its ``goals``)."""
    indexes = task.get(key)
    if isinstance(indexes, list):
        return set(indexes)
    goals = task.get("goals")
    return set(range(len(goals) if isinstance(goals, list) and goals else 1))


def _call_key(delegation_id: str) -> str:
    """The delegate_task call a unit row belongs to: split units are ``<call id>-<k>``."""
    return re.sub(r"-\d+$", "", str(delegation_id))


def _finished_tasks(row) -> list[tuple[int, str, dict[str, Any], dict[str, Any]]]:
    """``(task_index, status, entry, result)`` per settled task of one unit row; a task still waiting on its
    automatic resume is not settled. *entry* and *result* are the stored JSON as it is, and a row an older release
    wrote may hold secrets: a caller redacts whatever child text it returns (``_failed_tasks``). Scrubbing whole
    results here read every summary of every row only to return an index and a status."""
    task, result = row.task, row.result
    tasks = result["results"] if isinstance(result.get("results"), list) else [] if task.get("is_batch") else [result]
    if waiting_on_resume(result):  # every child waits on its automatic resume (or its one give-up failure)
        return []
    if not tasks and str(row.state).lower() in _FAILED_TASK_STATES:  # crash, stall or owner exit: no per-task rows
        tasks = [{"task_index": i, "error": result.get("error")} for i in sorted(_task_indexes(task, "task_indexes"))]
    if task.get("is_batch"):
        tasks = _indexed_entries(task, tasks)
    settled = []
    for entry in tasks:
        if waiting_on_resume(entry):
            continue
        index = _task_index(entry)
        status = str(entry.get("status") or row.state or "").lower()
        settled.append((0 if index is None else index, status, entry, result))
    return settled


def _task_index(entry: Any) -> Optional[int]:
    """*entry*'s ``task_index`` when it is a real index (an int, not a bool), else None."""
    index = entry.get("task_index") if isinstance(entry, dict) else None
    return index if isinstance(index, int) and not isinstance(index, bool) else None


def _indexed_entries(task: dict[str, Any], entries: list) -> list:
    """A batch row's entries, an entry that lost its ``task_index`` (corrupt or foreign row) dropped and every task
    no readable entry covers then reported ``unknown`` (as ``_recovered_results`` does), never as task 0's."""
    readable = [e for e in entries if _task_index(e) is not None]
    if len(readable) == len(entries):
        return entries
    lost = [_unfinished_entry(i, "unknown", "its result entry was unreadable (no valid task_index)")
            for i in sorted(_task_indexes(task, "task_indexes") - {e["task_index"] for e in readable})]
    return sorted([*readable, *lost], key=lambda e: e["task_index"])


def _failed_tasks(rows, limit: int) -> list[dict[str, Any]]:
    failed: list[dict[str, Any]] = []
    for row in rows:
        task = row.task
        if task.get("inline"):  # ran inside the tool call: its failures were returned there
            continue
        goals = task.get("goals") if isinstance(task.get("goals"), list) and task["goals"] else [task.get("goal") or ""]
        for index, status, entry, result in _finished_tasks(row):
            if status not in _FAILED_TASK_STATES:
                continue
            error = redact_child_value(entry.get("error") or result.get("error"))
            failed.append({
                "delegation_id": row.delegation_id, "task_index": index, "status": status,
                # ``goals`` is the whole call's list (split units store it too); task_index indexes it.
                "goal": str((goals[index] if 0 <= index < len(goals) else goals[0]) or ""),
                "error": str(error) if error else None,
                "dispatched_at": row.dispatched_at, "completed_at": row.completed_at})
    return failed[:limit]
