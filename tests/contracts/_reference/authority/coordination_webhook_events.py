"""The webhook event verbs of the reference coordination repository: one dict per row, keyed by ``(route, delivery_id)`` in insertion order."""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Sequence
from typing import Any, Callable, Optional

from persistence.authority.owner_stamp import OwnerStamp, RecordedOwner
from persistence.authority.webhook_events import (
    WEBHOOK_EVENT_MAX_AGE_SECONDS,
    WEBHOOK_EVENT_MAX_ATTEMPTS,
    WEBHOOK_EVENT_MAX_FINISHED_ROWS,
    WEBHOOK_EVENT_RETENTION_SECONDS,
    WEBHOOK_EVENT_RETRY_DELAYS_SECONDS,
    WEBHOOK_EVENT_TEXT_MAX_CHARS,
    AbandonedWebhookEvents,
    ClaimedWebhookEvent,
    WebhookEventRelease,
)

__all__ = ["WebhookEvents"]


class WebhookEvents:
    """The webhook event verbs; the host class provides ``_table``."""

    def _table(self, name: str) -> dict[Any, Any]:
        raise NotImplementedError

    def _events(self, state: Optional[str] = None) -> list[dict[str, Any]]:
        return [row for row in self._table("webhook_events").values() if state is None or row["state"] == state]

    def record_webhook_event(self, *, route: str, delivery_id: str, job_ref: str, event_type: str, text: str,
                             quiet: bool = False) -> bool:
        rows = self._table("webhook_events")
        if (route, delivery_id) in rows:
            return False
        rows[route, delivery_id] = {
            "key": (route, delivery_id), "route": route, "job_ref": job_ref, "event_type": event_type,
            "text": text[:WEBHOOK_EVENT_TEXT_MAX_CHARS], "received_at": time.time(), "state": "pending", "attempts": 0,
            "not_before": 0.0, "first_tried_at": None, "claim_id": None, "owner": None, "updated_at": time.time(), "quiet": quiet}
        if quiet:
            self._prune()
        return True

    def claim_webhook_events(self, *, job_refs: Sequence[str], claim_id: str, owner: OwnerStamp) -> tuple[ClaimedWebhookEvent, ...]:
        now = time.time()
        rows = [row for row in self._events("pending") if row["job_ref"] in job_refs]
        if all(row["quiet"] for row in rows):
            return ()
        for row in rows:
            row.update(state="claimed", claim_id=claim_id, owner=RecordedOwner(owner.pid, owner.started_at), updated_at=now)
            row["first_tried_at"] = now if row["first_tried_at"] is None else row["first_tried_at"]
        return tuple(ClaimedWebhookEvent(
            row["route"], row["event_type"], "" if row["quiet"] else row["text"], row["received_at"], row["quiet"]) for row in rows)

    def settle_webhook_events(self, *, claim_id: str) -> int:
        rows = [row for row in self._events("claimed") if row["claim_id"] == claim_id]
        for row in rows:
            row.update(state="settled", text="", claim_id=None, owner=None, updated_at=time.time())
        self._prune()
        return len(rows)

    def release_webhook_events(self, *, claim_id: str, error: str, spend_attempt: bool) -> WebhookEventRelease:
        return self._release(lambda row: row["claim_id"] == claim_id, error, spend_attempt=spend_attempt, back_off=spend_attempt)

    def recover_webhook_events(self, *, dead_owners: frozenset[RecordedOwner]) -> tuple[AbandonedWebhookEvents, ...]:
        return self._release(lambda row: row["owner"] in dead_owners, "the gateway stopped during the run", spend_attempt=True, back_off=False).abandoned

    def _release(self, mine: Callable[[dict[str, Any]], bool], error: str, *, spend_attempt: bool, back_off: bool) -> WebhookEventRelease:
        now, delays = time.time(), WEBHOOK_EVENT_RETRY_DELAYS_SECONDS
        kept, abandoned = [], Counter()
        for row in [row for row in self._events("claimed") if mine(row)]:
            due = not 0 < row["not_before"] - row["updated_at"] <= delays[-1]
            row.update(attempts=row["attempts"] + (spend_attempt and due), claim_id=None, owner=None, updated_at=now)
            over = row["attempts"] >= WEBHOOK_EVENT_MAX_ATTEMPTS or now - row["first_tried_at"] > WEBHOOK_EVENT_MAX_AGE_SECONDS
            row["state"] = "abandoned" if over else "pending"
            if over:
                abandoned[row["route"], row["job_ref"]] += not row["quiet"]
            else:
                kept.append(row)
        waking = [row for row in kept if not row["quiet"]]
        if back_off and kept:
            wait = delays[min(max(1, *(row["attempts"] for row in waking or kept)), len(delays)) - 1]
            for row in kept:
                row["not_before"] = now + wait
        self._prune()
        return WebhookEventRelease(
            next_attempt_at=min((row["not_before"] for row in waking), default=None),
            abandoned=tuple(AbandonedWebhookEvents(route, job_ref, count, error[:500]) for (route, job_ref), count in abandoned.items() if count))

    def list_webhook_claim_owners(self) -> frozenset[RecordedOwner]:
        return frozenset(row["owner"] for row in self._events("claimed"))

    def list_pending_webhook_jobs(self, *, due_only: bool = False, include_quiet: bool = False) -> tuple[str, ...]:
        return tuple(dict.fromkeys(row["job_ref"] for row in self._events("pending") if (include_quiet or not row["quiet"]) and (not due_only or row["not_before"] <= time.time())))

    def _prune(self) -> None:
        rows = self._table("webhook_events")
        finished = [row for row in rows.values() if row["state"] in ("settled", "abandoned") or (row["state"] == "pending" and row["quiet"])]
        fresh = [row for row in finished if row["updated_at"] >= time.time() - WEBHOOK_EVENT_RETENTION_SECONDS]
        kept = {row["key"] for row in fresh[-WEBHOOK_EVENT_MAX_FINISHED_ROWS:]}
        for row in finished:
            if row["key"] not in kept:
                del rows[row["key"]]
