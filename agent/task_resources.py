"""Who still uses the terminal sandbox and browser of a task id.

A turn that left its chat as a background job runs beside the chat's next turn under the same task id, so
the per-turn cleanup of either one waits for the other: the last to end cleans up.
"""

import logging
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from terminal_backends.lifecycle import is_persistent_env

logger = logging.getLogger(__name__)

_CLEANUP_PATIENCE_S = 30.0

_changed = threading.Condition()
_holders: dict[str, list[Any]] = {}
_cleaning: set[str] = set()


def _leave_locked(agent: Any, task_id: str) -> None:
    left = [holder for holder in _holders.pop(task_id, []) if holder is not agent]
    if left:
        _holders[task_id] = left


@contextmanager
def hold_task_resources(agent: Any, task_id: str) -> Iterator[None]:
    """*agent*'s turn may use what *task_id* owns; a cleanup already under way finishes first."""
    with _changed:
        _changed.wait_for(lambda: task_id not in _cleaning, timeout=_CLEANUP_PATIENCE_S)
        _holders.setdefault(task_id, []).append(agent)
    try:
        yield
    finally:
        with _changed:
            _leave_locked(agent, task_id)


def cleanup_task_resources(agent: Any, task_id: str) -> None:
    """End *agent*'s hold; the last turn on *task_id* frees its sandbox and browser."""
    with _changed:
        _leave_locked(agent, task_id)
        if task_id in _holders or task_id in _cleaning:
            return
        _cleaning.add(task_id)
    try:
        _release(agent, task_id)
    finally:
        with _changed:
            _cleaning.discard(task_id)
            _changed.notify_all()


def _release(agent: Any, task_id: str) -> None:
    """Persistent sandboxes and headed browsers stay: the idle reaper handles them."""
    import run_agent  # health: allow PLC0415 -- run_agent imports the agent package

    def headed(_task_id: str) -> bool:
        from browser.session_cloud import is_headed_mode  # health: allow PLC0415 -- the browser stack loads on first use
        return is_headed_mode()

    for label, stays, cleanup in (("sandbox", is_persistent_env, run_agent.cleanup_vm),
                                  ("browser", headed, run_agent.cleanup_browser)):
        try:
            if stays(task_id):
                if agent.verbose_logging:
                    logger.debug("The %s of task %s stays for the idle reaper", label, task_id)
            else:
                cleanup(task_id)
        except Exception:  # health: allow BLE001 -- a failed cleanup must not fail the turn that ended
            if agent.verbose_logging:
                logger.warning("Failed to clean up the %s of task %s", label, task_id, exc_info=True)
