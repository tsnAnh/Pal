"""A /loop tick's turn runs only while its loop still holds the tick's claim.

A tick is claimed with a token (``LoopState.queued_turn``) that names the turn it runs as: the admission
identity ``["loop-tick", route, <token>]``. Under a session authority that turn may wait in the
durable FIFO behind a running reply; a ``/loop stop``, ``off``, ``clear`` or a replacing ``/loop`` drops
the claim meanwhile, and the turn must then never run. The admitted turn carries the identity as its
``message_id``; the adapter path (no authority) carries the token in ``metadata[LOOP_TICK_METADATA]``.
"""
from __future__ import annotations

import json
import logging
from typing import Any, Optional

from agent.subagents import background

logger = logging.getLogger("gateway.run")

LOOP_TICK_METADATA = "loop_tick_id"

# Keyed by a /loop tick's claim token or a scheduled heartbeat's route.
_moved_ticks: dict[str, str] = {}
# Keyed by job: the loop's end is announced after that job's report, as it is after a reply in the chat.
_loop_notices: dict[str, str] = {}


def hold_moved_tick(tick: str, job_id: str) -> None:
    _moved_ticks[tick] = job_id


def release_moved_tick(tick: str) -> None:
    _moved_ticks.pop(tick, None)


def moved_tick_runs(tick: str) -> bool:
    job_id = _moved_ticks.get(tick)
    return job_id is not None and background.is_live(job_id)


def complete_moved_tick(claim: str, final_response: str) -> str:
    from hermes_cli.loops import LoopManager, list_active_loops
    for session_id, state in list_active_loops():
        if state.queued_turn == claim and (mgr := LoopManager(session_id)).owns_tick(claim):
            return mgr.complete_tick(final_response)["message"]
    return ""


def leave_loop_notice(job_id: str, notice: str) -> None:
    _loop_notices[job_id] = notice


def take_loop_notice(event: Any) -> str:
    try:
        producer, job_id, _incarnation = json.loads(getattr(event, "message_id", None) or "")
    except (TypeError, ValueError):
        return ""
    return _loop_notices.pop(job_id, "") if producer == "async_delegation" else ""


def loop_tick_id(event: Any) -> Optional[str]:
    """The loop-tick claim token *event* runs as, or None for any other turn."""
    if event is None:
        return None
    token = (getattr(event, "metadata", None) or {}).get(LOOP_TICK_METADATA)
    if isinstance(token, str) and token:
        return token
    return claim_of_identity(getattr(event, "message_id", None))


def claim_of_identity(identity: Any) -> Optional[str]:
    """The claim token in a ``["loop-tick", route, <token>]`` admission identity, else None."""
    if not isinstance(identity, str) or not identity.startswith('["loop-tick"'):
        return None
    try:
        parts = json.loads(identity)
    except ValueError:
        return None
    return parts[2] if isinstance(parts, list) and len(parts) == 3 and isinstance(parts[2], str) else None


async def loop_tick_is_current(runner: Any, event: Any, session_id: str) -> bool:
    """False when *event* is a loop tick whose loop no longer holds its claim (stopped, replaced, paused),
    or one that reaches its turn under ``hermes pause``: it was queued before the pause, and as an
    internal turn it skips the inbound estop gate. That claim is released without spending a run, so
    the tick stays due for the watcher after ``hermes resume``."""
    tick = loop_tick_id(event)
    if tick is None:
        return True
    from agent.estop import check_paused

    paused = check_paused("loop", logger)

    def owned() -> bool:
        from hermes_cli.loops import LoopManager
        ids = dict.fromkeys(filter(None, (session_id, (getattr(event, "metadata", None) or {}).get("gateway_session_id"))))
        for sid in ids:
            mgr = LoopManager(session_id=sid)
            if mgr.owns_tick(tick):
                if paused:
                    mgr.abandon_tick(keep_due=True)
                return not paused
        return False

    if await runner._run_in_executor_with_context(owned):
        return True
    if not paused:
        logger.info("Dropping a /loop tick whose loop was stopped or replaced before it ran (%s)", tick)
    return False
