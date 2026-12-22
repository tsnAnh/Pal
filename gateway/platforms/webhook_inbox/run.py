"""One pass over a job's waiting events, on a worker thread inside the routed profile's scope. The claim is settled or
released here, not by the task that started the pass: a cancelled task (adapter reconnect, shutdown) leaves the thread
running, and its events must still get their outcome."""

import logging
import time
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import partial
from typing import Any, Optional

from cron.jobs import AmbiguousJobReference, resolve_job_ref
from cron.scheduler_prompt import run_context_is_blocked
from gateway.platforms.webhook_inbox import store
from gateway.platforms.webhook_inbox.context import cron_event_context
from persistence.authority.webhook_events import WEBHOOK_EVENT_RETRY_DELAYS_SECONDS, ClaimedWebhookEvent
from tools import cronjob_tools

logger = logging.getLogger(__name__)


@dataclass
class JobEvents:
    """The events of one job reference. ``unfinished`` is the outcome of a run the store refused to record: it is
    recorded before anything else is claimed, so a success is not shown twice and a failure is not stranded."""

    job_ref: str
    busy_retry_seconds: float
    unavailable_retry_seconds: float
    unfinished: Optional[Callable[[], Optional[float]]] = None
    last_refusal: Optional[str] = None

    def run(self) -> Optional[float]:
        """Fire the job once for all its waiting events; seconds until the next pass, or None when none is owed."""
        if self.unfinished is not None:
            self._finish(self.unfinished)
        claim_id = uuid.uuid4().hex
        events = store.claim(self._same_job_refs(), claim_id)
        if not events:
            return None
        result = self._fire(events)
        return self._finish(lambda: self._record(claim_id, sum(not event.quiet for event in events), result))

    def _fire(self, events: Sequence[ClaimedWebhookEvent]) -> dict[str, Any]:
        try:
            context = cron_event_context(events, partial(run_context_is_blocked, _job(self.job_ref) or {}))
            return cronjob_tools.execute_job_for_event(self.job_ref, context)
        except Exception as exc:
            logger.exception("[webhook] cron-trigger failed job=%s", self.job_ref)
            return {"claimed": True, "success": False, "error": str(exc) or type(exc).__name__}

    def _finish(self, outcome: Callable[[], Optional[float]]) -> Optional[float]:
        self.unfinished = outcome
        delay = outcome()
        self.unfinished = None
        return delay

    def _same_job_refs(self) -> list[str]:
        """Every waiting reference to this job: one route may name it by id, another by name."""
        job_id = _job_id(self.job_ref)
        others = {ref for ref in store.waiting_job_refs() if job_id is not None and _job_id(ref) == job_id}
        return sorted(others | {self.job_ref})

    def _record(self, claim_id: str, count: int, result: dict[str, Any]) -> Optional[float]:
        if result["success"] or result.get("completed"):
            store.settle(claim_id)
            self.last_refusal = None
            logger.info("[webhook] cron-trigger job=%s ran for %d event(s)", self.job_ref, count)
            return None
        error = str(result.get("error") or "the run failed")
        busy = error in cronjob_tools.EVENT_JOB_BUSY
        refused = busy or not result["claimed"]
        released = store.release(claim_id, error=error, spend_attempt=not refused)
        if not refused:
            logger.warning("[webhook] cron-trigger job=%s failed with %d event(s): %s", self.job_ref, count, error)
        elif error != self.last_refusal:  # asked again every few seconds; said once
            logger.info("[webhook] cron-trigger job=%s: %d event(s) wait: %s", self.job_ref, count, error)
        self.last_refusal = error if refused else None
        if released.next_attempt_at is None:
            return None
        if refused:
            return self.busy_retry_seconds if busy else self.unavailable_retry_seconds
        return min(max(released.next_attempt_at - time.time(), 0.0), WEBHOOK_EVENT_RETRY_DELAYS_SECONDS[-1])


def _job(job_ref: str) -> Optional[dict[str, Any]]:
    try:
        return resolve_job_ref(job_ref)
    except AmbiguousJobReference:
        return None


def _job_id(job_ref: str) -> Optional[str]:
    job = _job(job_ref)
    return job["id"] if job else None
