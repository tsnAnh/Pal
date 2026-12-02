"""The agent turn whose tool call is executing on this thread, for code a tool handler calls back into.

A plugin tool that fans out into more tool calls (``ctx.dispatch_tool``) has no handle on the turn it
runs in; the executor binds one here around the dispatch of each call, so those inner calls can be
run through the same policy as a direct call. Outside a bound call there is no turn and ``None`` comes
back: callers refuse rather than fall back to an unmanaged path.
"""

from __future__ import annotations

import contextlib
import weakref
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, Callable, Iterator


@dataclass(frozen=True)
class RunningToolTurn:
    agent: Any
    task_id: str


_RUNNING: ContextVar[tuple[weakref.ref, str] | None] = ContextVar("hermes_running_tool_turn", default=None)


@contextlib.contextmanager
def bound_running_tool_turn(agent: Any, task_id: str) -> Iterator[None]:
    """Weakly held: asyncio and executor context snapshots outlive the call and must not pin the agent."""
    token = _RUNNING.set((weakref.ref(agent), task_id))
    try:
        yield
    finally:
        _RUNNING.reset(token)


def running_tool_turn() -> RunningToolTurn | None:
    bound = _RUNNING.get()
    if bound is None:
        return None
    agent = bound[0]()
    return RunningToolTurn(agent, bound[1]) if agent is not None else None


_ADMISSION: ContextVar[Callable[[], str | None] | None] = ContextVar("hermes_call_admission", default=None)


@contextlib.contextmanager
def bound_call_admission(check: Callable[[], str | None]) -> Iterator[None]:
    token = _ADMISSION.set(check)
    try:
        yield
    finally:
        _ADMISSION.reset(token)


def call_admission_refusal() -> str | None:
    """The refusal of the managed call executing on this thread, or None to proceed. A handler asks right
    before it dispatches, after any owner approval it waited on, so a grant given after the call lost its
    authorization cannot still run it."""
    check = _ADMISSION.get()
    return check() if check is not None else None
