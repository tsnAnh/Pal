"""Lets a running compression give way so its turn can leave the chat.

The attempt is cancelled at its commit fence, so nothing of it is written. Its thread then waits
until the turn has moved and compresses again in the turn's own session.
"""

import logging
import threading
import time
from concurrent.futures import Future
from typing import Any

logger = logging.getLogger(__name__)

_PARK_LIMIT_S = 30.0


def _fence_lock(agent: Any) -> Any:
    return vars(agent).setdefault("_compression_commit_fence_lock", threading.RLock())


def give_way(agent: Any) -> None:
    """Cancel the attempts in flight; one that is already committing finishes first."""
    with _fence_lock(agent):
        stack = vars(agent).get("_compression_commit_fence_stack")
        if not stack:
            return
        cancelled = [registration.fence.try_cancel_before_commit() for registration in stack]
        if any(cancelled):
            vars(agent).setdefault("_compression_resume", threading.Event())
            vars(agent).setdefault("_compression_settled", Future())
            logger.info("Compression of %s gives way to a waiting message", agent.session_id)


def resume(agent: Any) -> None:
    """The move is settled: let the waiting compression run."""
    if (pending := vars(agent).get("_compression_resume")) is not None:
        pending.set()


def settled(agent: Any) -> None:
    """The compression that gave way is over, however it ended."""
    if (work := vars(agent).pop("_compression_settled", None)) is not None:
        work.set_result(None)


def wait_for_move(agent: Any, messages: list) -> bool:
    """After an attempt, wait out the move it gave way to. True when it has to be run again."""
    if (pending := vars(agent).get("_compression_resume")) is None:
        return False
    agent._session_messages = messages
    agent._compression_parked = True
    deadline = time.monotonic() + _PARK_LIMIT_S
    try:
        while not pending.wait(0.05):
            if agent._interrupt_requested:
                return False
            if time.monotonic() >= deadline:
                logger.warning("Turn of %s was not moved in %.0fs; compressing where it is", agent.session_id,
                               _PARK_LIMIT_S)
                break
    finally:
        with _fence_lock(agent):
            agent._compression_parked = False
            vars(agent).pop("_compression_resume", None)
    return not agent._interrupt_requested
