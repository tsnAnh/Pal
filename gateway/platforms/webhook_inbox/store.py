"""The inbox of the ACTIVE profile scope: every function here opens the store of ``get_hermes_home()``, so callers enter
the routed profile's scope first."""

import asyncio
import contextvars
import logging
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from typing import Any, Optional

from agent.daemon_pool import DaemonThreadPoolExecutor
from gateway.delivery_ledger import _owner_alive, _owner_stamp
from persistence.authority.owner_stamp import OwnerStamp
from persistence.authority.webhook_events import (
    WEBHOOK_EVENT_TEXT_MAX_CHARS, AbandonedWebhookEvents, ClaimedWebhookEvent, WebhookEventRelease)
from persistence_assembly import open_persistence, profile_scope

logger = logging.getLogger(__name__)

# Below the 10 s most senders wait for an answer.
COMMIT_WAIT_SECONDS = 8.0
_TRUNCATED = " [truncated]"
# Its own threads: cron runs hold the loop's default executor for minutes, and a commit queued behind them would
# answer 503. Daemon: a commit still running at exit was never acknowledged.
_commits: ThreadPoolExecutor = DaemonThreadPoolExecutor(max_workers=2, thread_name_prefix="webhook-inbox")


@contextmanager
def _ledger():
    with open_persistence(profile_scope()) as store:
        yield store.coordination


def _bounded(text: str) -> str:
    if len(text) <= WEBHOOK_EVENT_TEXT_MAX_CHARS:
        return text
    return text[:WEBHOOK_EVENT_TEXT_MAX_CHARS - len(_TRUNCATED)] + _TRUNCATED


def record(*, route: str, delivery_id: str, job_ref: str, event_type: str, text: str, quiet: bool = False) -> bool:
    with _ledger() as ledger:
        return ledger.record_webhook_event(
            route=route, delivery_id=delivery_id, job_ref=job_ref, event_type=event_type, text=_bounded(text),
            quiet=quiet)


async def commit_event(*, on_late_commit: Optional[Callable[[], None]], **event: Any) -> Optional[bool]:
    """Commit one event off the loop: True when stored, False for a delivery id the route already has, None when it
    is not known to be stored (the sender must be told to retry). A commit that lands after the wait, or after the
    request was cancelled, still has to reach a run: ``on_late_commit`` is called on the loop (None: a quiet event, which
    starts no run)."""
    context = contextvars.copy_context()
    commit = asyncio.get_running_loop().run_in_executor(_commits, lambda: context.run(record, **event))
    try:
        done, _ = await asyncio.wait({commit}, timeout=COMMIT_WAIT_SECONDS)
    finally:
        if not commit.done():
            commit.add_done_callback(lambda late: _late_commit(late, on_late_commit, event))
    if not done:
        logger.error("[webhook] event of route %s not stored within %.0f s", event["route"], COMMIT_WAIT_SECONDS)
        return None
    if commit.exception() is not None:
        logger.error("[webhook] event of route %s could not be stored", event["route"], exc_info=commit.exception())
        return None
    return commit.result()


def _late_commit(commit: "asyncio.Future[bool]", on_late_commit: Optional[Callable[[], None]],
                 event: dict[str, Any]) -> None:
    if commit.cancelled() or commit.exception() is not None:
        logger.error("[webhook] late commit of an event of route %s failed; its sender was told to retry", event["route"])
    elif commit.result() and on_late_commit is not None:
        on_late_commit()


def claim(job_refs: Sequence[str], claim_id: str) -> tuple[ClaimedWebhookEvent, ...]:
    pid, started_at = _owner_stamp()
    with _ledger() as ledger:
        return ledger.claim_webhook_events(
            job_refs=job_refs, claim_id=claim_id, owner=OwnerStamp(pid=pid, started_at=started_at))


def settle(claim_id: str) -> int:
    with _ledger() as ledger:
        return ledger.settle_webhook_events(claim_id=claim_id)


def release(claim_id: str, *, error: str, spend_attempt: bool) -> WebhookEventRelease:
    with _ledger() as ledger:
        released = ledger.release_webhook_events(claim_id=claim_id, error=error, spend_attempt=spend_attempt)
    _warn_abandoned(released.abandoned)
    return released


def waiting_job_refs() -> tuple[str, ...]:
    """Every job reference with an event waiting, quiet ones too."""
    with _ledger() as ledger:
        return ledger.list_pending_webhook_jobs(include_quiet=True)


def recover(*, due_only: bool) -> tuple[str, ...]:
    """Return the claims of dead processes to pending; the jobs that have waking events waiting (``due_only``: leave
    out those still in their backoff)."""
    with _ledger() as ledger:
        dead = frozenset(owner for owner in ledger.list_webhook_claim_owners()
                         if not _owner_alive(owner.pid, owner.started_at))
        if dead:
            _warn_abandoned(ledger.recover_webhook_events(dead_owners=dead))
        return ledger.list_pending_webhook_jobs(due_only=due_only)


def _warn_abandoned(abandoned: Sequence[AbandonedWebhookEvents]) -> None:
    for batch in abandoned:
        logger.warning("[webhook] gave up on %d event(s) of route=%s job=%s: no run ended successfully with them; "
                       "last error: %s", batch.count, batch.route, batch.job_ref, batch.last_error)
