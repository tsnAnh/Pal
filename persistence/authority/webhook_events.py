"""The webhook event ledger (``webhook_events``): every delivery a ``cron_job`` route accepted, kept until a run of its job saw it.

States: ``pending`` (committed, waiting for a run), ``claimed`` (a run has it), ``settled`` (that run ended successfully) and ``abandoned`` (out of attempts, or too long after its first try). ``(route, delivery_id)`` is unique for as long as the row is kept, so a provider retry is recognised across restarts. The row holds the rendered text only, never the payload, a header, a signature or a secret; settling clears the text, because only the delivery id is still needed.

A ``quiet`` row is recorded but is no reason to run its job: it waits for the job's next waking row and shares its claim and outcome. Nothing ever has to pick it up, so a waiting quiet row is pruned like a finished one.

A claim is a batch: one ``claim_id`` stamped on every row a run takes, in one write, so two processes never share a row. An attempt is spent only by a row that was due (its backoff had passed) when it was claimed: during an outage every new event starts a run, and those extra runs must not burn the attempts of the events already waiting.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Optional, Protocol

from .owner_stamp import OwnerStamp, RecordedOwner

__all__ = [
    "WEBHOOK_EVENT_MAX_AGE_SECONDS",
    "WEBHOOK_EVENT_MAX_ATTEMPTS",
    "WEBHOOK_EVENT_MAX_FINISHED_ROWS",
    "WEBHOOK_EVENT_RETENTION_SECONDS",
    "WEBHOOK_EVENT_RETRY_DELAYS_SECONDS",
    "WEBHOOK_EVENT_TEXT_MAX_CHARS",
    "AbandonedWebhookEvents",
    "ClaimedWebhookEvent",
    "WebhookEventLedger",
    "WebhookEventRelease",
]

#: Rendered text kept per event, in characters.
WEBHOOK_EVENT_TEXT_MAX_CHARS = 2000
#: Wait after the first, second, ... failed run; the last one repeats.
WEBHOOK_EVENT_RETRY_DELAYS_SECONDS = (60.0, 300.0, 900.0, 3600.0)
#: Failed runs an event may spend. Twelve reach about 8 hours, past a 5-hour provider quota window.
WEBHOOK_EVENT_MAX_ATTEMPTS = 12
#: An event released this long after its first try is abandoned. Counted from the first try, so an event that waited out a gateway downtime is still shown to a run.
WEBHOOK_EVENT_MAX_AGE_SECONDS = 24 * 3600.0
#: Settled, abandoned and waiting quiet rows older than this are pruned.
WEBHOOK_EVENT_RETENTION_SECONDS = 14 * 24 * 3600.0
#: Settled, abandoned and waiting quiet rows the prune keeps; waiting waking rows are never pruned.
WEBHOOK_EVENT_MAX_FINISHED_ROWS = 50_000


@dataclass(frozen=True, slots=True)
class ClaimedWebhookEvent:
    """One event as the run that claimed it is told about it. A quiet one has no text: runs only count them, and a job that rarely wakes can have tens of thousands waiting."""

    route: str
    event_type: str
    text: str
    received_at: float
    quiet: bool = False


@dataclass(frozen=True, slots=True)
class AbandonedWebhookEvents:
    """Events of one route and job given up together, for the caller's warning."""

    route: str
    job_ref: str
    count: int
    last_error: str


@dataclass(frozen=True, slots=True)
class WebhookEventRelease:
    """What a release left: ``next_attempt_at`` is when the released waking events are due again (None when none is waiting). ``abandoned`` leaves out quiet events."""

    next_attempt_at: Optional[float]
    abandoned: tuple[AbandonedWebhookEvents, ...]


class WebhookEventLedger(Protocol):
    """The webhook event verbs (module docstring); each write is one transaction."""

    def record_webhook_event(self, *, route: str, delivery_id: str, job_ref: str, event_type: str, text: str,
                             quiet: bool = False) -> bool:
        """Insert a ``pending`` row, its text cut to the cap; False when this route already has the delivery id, in any state. A ``quiet`` insert prunes, as its job may never run."""
        ...

    def claim_webhook_events(self, *, job_refs: Sequence[str], claim_id: str, owner: OwnerStamp) -> tuple[ClaimedWebhookEvent, ...]:
        """Claim every ``pending`` row of ``job_refs``, unless all of them are quiet, for ``claim_id``, in arrival order (insertion order, so a clock change cannot reorder them)."""
        ...

    def settle_webhook_events(self, *, claim_id: str) -> int:
        """``claimed`` rows of ``claim_id`` become ``settled`` and lose their text; the number settled."""
        ...

    def release_webhook_events(self, *, claim_id: str, error: str, spend_attempt: bool) -> WebhookEventRelease:
        """``claimed`` rows of ``claim_id`` go back to ``pending``, or to ``abandoned`` when out of attempts or too old. ``spend_attempt`` (the run failed) counts the attempt of each row that was due and moves the whole batch to the backoff its most-tried waking row earned; without it (the job was busy, paused or missing) nothing is counted or moved."""
        ...

    def recover_webhook_events(self, *, dead_owners: frozenset[RecordedOwner]) -> tuple[AbandonedWebhookEvents, ...]:
        """Release every claim of ``dead_owners`` as a failed run, keeping the rows due now; what ran out of attempts is returned."""
        ...

    def list_webhook_claim_owners(self) -> frozenset[RecordedOwner]:
        """The distinct owner stamps of ``claimed`` rows."""
        ...

    def list_pending_webhook_jobs(self, *, due_only: bool = False, include_quiet: bool = False) -> tuple[str, ...]:
        """The distinct job references of ``pending`` waking rows, the one waiting longest first. ``due_only``: leave out rows whose backoff has not passed. ``include_quiet``: count quiet rows as well."""
        ...
