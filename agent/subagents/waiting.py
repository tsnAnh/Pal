"""A background unit that waits in its bot's line: its built children, and what a restart rebuilds them from."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from agent.subagents.child_run import _close_child, _detach_child
from agent.subagents.progress import _safe_progress
from agent.subagents.registry import _forget_queued_subagent
from agent.subagents.resumable import release_unstarted
from persistence.authority.owner_stamp import RecordedOwner

_STEER_HEADING = "Update from your parent, sent while this task waited to start:"


@dataclass(frozen=True)
class LinePlace:
    """The job a restart puts back in line: its id, when it was asked for, the dead process that left it,
    and its subagents' own ids and toolsets."""

    delegation_id: str
    dispatched_at: float
    left_by: RecordedOwner
    rebuild: tuple[dict[str, Any], ...] = ()


def release_unstarted_child(parent_agent: Any, child: Any, why: str, *, admission_failed: bool = False) -> None:
    """Teardown for a child whose run never started (``_run_single_child``'s finally never runs for it). Its card row
    was announced queued, so it gets the one terminal event a run would have sent, through the child's own relay
    (owner identity stamped) and while it is still attached to its parent."""
    _safe_progress(getattr(child, "tool_progress_callback", None), "subagent.complete", preview=why,
                   status="interrupted", summary=why, duration_seconds=0)
    release_unstarted(child, admission_failed=admission_failed)
    _forget_queued_subagent(getattr(child, "_subagent_id", None), child)
    _detach_child(parent_agent, child)
    _close_child(child, "Failed to close a subagent that never started")


def _with_update(text: Optional[str], update: str) -> str:
    return "\n\n".join(part for part in (text, f"{_STEER_HEADING}\n{update}") if part)


class WaitingUnit:
    """``children`` is the unit's own ``(index, task, child)`` list, so an edit here is what later runs.
    ``respawn`` is the JSON a restarted gateway starts the unit from; None when it cannot be rebuilt."""

    def __init__(self, parent_agent: Any, children: list[tuple[int, dict[str, Any], Any]],
                 respawn: Optional[dict[str, Any]]) -> None:
        self.parent_agent, self.children, self.respawn = parent_agent, children, respawn

    def _slot(self, subagent_id: str) -> Optional[int]:
        return next((k for k, (_, _, child) in enumerate(self.children)
                     if getattr(child, "_subagent_id", None) == subagent_id), None)

    def steer(self, subagent_id: str, text: str) -> bool:
        if (slot := self._slot(subagent_id)) is None:
            return False
        index, task, child = self.children[slot]
        if isinstance(getattr(child, "_delegate_continue_history", None), list):
            self.children[slot] = (index, {**task, "goal": _with_update(task["goal"], text)}, child)
            if self.respawn:
                self.respawn["message"] = _with_update(self.respawn["message"], text)
            return True
        child._delegate_context = _with_update(getattr(child, "_delegate_context", None), text)
        if self.respawn:
            spec = self.respawn["tasks"][slot]
            spec["context"] = _with_update(spec.get("context"), text)
        return True

    def take(self, subagent_id: str) -> Any:
        """Remove one subagent from the unit and return it, or None."""
        if (slot := self._slot(subagent_id)) is None:
            return None
        _, _, child = self.children.pop(slot)
        if self.respawn and "tasks" in self.respawn:
            self.respawn["tasks"].pop(slot)
            self.respawn["rebuild"].pop(slot)
        return child

    def release(self, why: str) -> None:
        for _, _, child in self.children:
            self.release_child(child, why)

    def release_child(self, child: Any, why: str) -> None:
        release_unstarted_child(self.parent_agent, child, why)
