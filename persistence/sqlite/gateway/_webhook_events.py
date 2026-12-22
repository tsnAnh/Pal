"""The webhook event verbs of the SQLite ``CoordinationRepository``: the ``webhook_events`` rows of the bound profile's
``state.db``, each verb one transaction on the store's writer.

The ledger creates its own table (``_ledger_setup``), which an older gateway never reads. A claim is one UPDATE guarded on
``state='pending'`` inside a ``BEGIN IMMEDIATE`` transaction; settling and releasing are guarded on the claim id, so a
claim another process recovered in the meantime is not touched."""

from __future__ import annotations

import sqlite3
import time
from collections import Counter
from collections.abc import Sequence
from typing import Any, Callable, TypeVar

from persistence.authority.owner_stamp import OwnerStamp, RecordedOwner
from persistence.authority.webhook_events import (
    WEBHOOK_EVENT_MAX_AGE_SECONDS, WEBHOOK_EVENT_MAX_ATTEMPTS, WEBHOOK_EVENT_MAX_FINISHED_ROWS,
    WEBHOOK_EVENT_RETENTION_SECONDS, WEBHOOK_EVENT_RETRY_DELAYS_SECONDS, WEBHOOK_EVENT_TEXT_MAX_CHARS,
    AbandonedWebhookEvents, ClaimedWebhookEvent, WebhookEventRelease,
)

from .._backend import translated

__all__ = ["WebhookEventVerbs", "ensure_webhook_events_table"]

T = TypeVar("T")

_ERROR_MAX_CHARS = 500
_LOST_CLAIM_ERROR = "the gateway stopped during the run"
_PRUNABLE = "(state IN ('settled', 'abandoned') OR (state='pending' AND quiet=1))"


def ensure_webhook_events_table(conn) -> None:
    conn.execute(
        """CREATE TABLE IF NOT EXISTS webhook_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            route TEXT NOT NULL,
            delivery_id TEXT NOT NULL,
            job_ref TEXT NOT NULL,
            event_type TEXT NOT NULL,
            text TEXT NOT NULL,
            quiet INTEGER NOT NULL DEFAULT 0,
            received_at REAL NOT NULL,
            state TEXT NOT NULL DEFAULT 'pending',
            attempts INTEGER NOT NULL DEFAULT 0,
            not_before REAL NOT NULL DEFAULT 0,
            first_tried_at REAL,
            claim_id TEXT,
            owner_pid INTEGER,
            owner_started_at INTEGER,
            updated_at REAL NOT NULL,
            last_error TEXT,
            UNIQUE (route, delivery_id)
        )"""
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_webhook_events_state ON webhook_events (state, quiet, job_ref, updated_at)")


def _prune_unlocked(conn, now: float) -> None:
    conn.execute(f"DELETE FROM webhook_events WHERE {_PRUNABLE} AND updated_at < ?",
                 (now - WEBHOOK_EVENT_RETENTION_SECONDS,))
    conn.execute(
        f"""DELETE FROM webhook_events WHERE id IN (
              SELECT id FROM webhook_events WHERE {_PRUNABLE} ORDER BY id DESC LIMIT -1 OFFSET ?)""",
        (WEBHOOK_EVENT_MAX_FINISHED_ROWS,))


def _was_due(not_before: float, claimed_at: float) -> bool:
    """A backoff further ahead than the longest delay was written before the clock moved back: it counts as passed."""
    return not 0 < not_before - claimed_at <= WEBHOOK_EVENT_RETRY_DELAYS_SECONDS[-1]


def _retry_delay(attempts: int) -> float:
    delays = WEBHOOK_EVENT_RETRY_DELAYS_SECONDS
    return delays[min(max(attempts, 1), len(delays)) - 1]


def _abandon(conn, rows: Sequence[tuple[int, str, str, bool]], attempts: dict[int, int], error: str,
             now: float) -> tuple[AbandonedWebhookEvents, ...]:
    conn.executemany(
        """UPDATE webhook_events SET state='abandoned', attempts=?, claim_id=NULL, owner_pid=NULL,
               owner_started_at=NULL, updated_at=?, last_error=? WHERE id=?""",
        [(attempts[event_id], now, error, event_id) for event_id, _route, _job_ref, _quiet in rows])
    counts = Counter((route, job_ref) for _id, route, job_ref, quiet in rows if not quiet)
    return tuple(AbandonedWebhookEvents(route=route, job_ref=job_ref, count=count, last_error=error)
                 for (route, job_ref), count in counts.items())


def _release_unlocked(conn, where: str, params: Sequence[Any], *, error: str, spend_attempt: bool,
                      back_off: bool, now: float) -> WebhookEventRelease:
    rows = conn.execute(
        f"""SELECT id, route, job_ref, attempts, not_before, first_tried_at, updated_at, quiet FROM webhook_events
            WHERE state='claimed' AND {where}""", params).fetchall()
    error = error[:_ERROR_MAX_CHARS]
    attempts = {event_id: spent + int(spend_attempt and _was_due(not_before, claimed_at))
                for event_id, _route, _job, spent, not_before, _tried, claimed_at, _quiet in rows}
    kept: dict[int, float] = {}
    waking: set[int] = set()
    given_up: list[tuple[int, str, str, bool]] = []
    for event_id, route, job_ref, _spent, not_before, tried_at, _claimed_at, quiet in rows:
        if attempts[event_id] >= WEBHOOK_EVENT_MAX_ATTEMPTS or now - tried_at > WEBHOOK_EVENT_MAX_AGE_SECONDS:
            given_up.append((event_id, route, job_ref, quiet))
        else:
            kept[event_id] = not_before
            if not quiet:
                waking.add(event_id)
    if back_off and kept:
        kept = dict.fromkeys(kept, now + _retry_delay(max(attempts[event_id] for event_id in waking or kept)))
    conn.executemany(
        """UPDATE webhook_events SET state='pending', attempts=?, not_before=?, claim_id=NULL, owner_pid=NULL,
               owner_started_at=NULL, updated_at=?, last_error=? WHERE id=?""",
        [(attempts[event_id], not_before, now, error, event_id) for event_id, not_before in kept.items()])
    abandoned = _abandon(conn, given_up, attempts, error, now)
    _prune_unlocked(conn, now)
    return WebhookEventRelease(next_attempt_at=min((kept[event_id] for event_id in waking), default=None), abandoned=abandoned)


class WebhookEventVerbs:
    """The webhook event verbs; the host class provides ``_ledger_write``, ``_ledger_read`` and ``_ledger_setup``."""

    _ledger_write: Callable[..., Any]
    _ledger_read: Callable[..., Any]
    _ledger_setup: Callable[..., Any]

    def _webhook_event_write(self, fn: Callable[[sqlite3.Connection], T]) -> T:
        with translated():
            self._ledger_setup(ensure_webhook_events_table)
            return self._ledger_write(fn)

    def _webhook_event_read(self, sql: str, params: Sequence[Any] = ()) -> list[Any]:
        with translated():
            self._ledger_setup(ensure_webhook_events_table)
            return self._ledger_read(lambda conn: conn.execute(sql, params).fetchall())

    def record_webhook_event(self, *, route: str, delivery_id: str, job_ref: str, event_type: str, text: str,
                             quiet: bool = False) -> bool:
        now = time.time()

        def _do(conn):
            stored = conn.execute(
                """INSERT INTO webhook_events (route, delivery_id, job_ref, event_type, text, quiet, received_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (route, delivery_id) DO NOTHING""",
                (route, delivery_id, job_ref, event_type, text[:WEBHOOK_EVENT_TEXT_MAX_CHARS], quiet, now, now)
            ).rowcount == 1
            if quiet and stored:
                _prune_unlocked(conn, now)
            return stored

        return self._webhook_event_write(_do)

    def claim_webhook_events(self, *, job_refs: Sequence[str], claim_id: str,
                             owner: OwnerStamp) -> tuple[ClaimedWebhookEvent, ...]:
        now = time.time()
        waiting = f"state='pending' AND job_ref IN ({', '.join('?' for _ in job_refs)})"

        def _do(conn):
            if conn.execute(f"SELECT 1 FROM webhook_events WHERE {waiting} AND quiet=0 LIMIT 1", (*job_refs,)
                            ).fetchone() is None:
                return []
            conn.execute(
                f"""UPDATE webhook_events SET state='claimed', claim_id=?, owner_pid=?, owner_started_at=?, updated_at=?,
                        first_tried_at=COALESCE(first_tried_at, ?)
                    WHERE {waiting}""",
                (claim_id, owner.pid, owner.started_at, now, now, *job_refs))
            return conn.execute("""SELECT route, event_type, CASE quiet WHEN 0 THEN text ELSE '' END, received_at, quiet
                                   FROM webhook_events
                                   WHERE state='claimed' AND claim_id=? ORDER BY id""", (claim_id,)).fetchall()

        return tuple(ClaimedWebhookEvent(route=route, event_type=event_type, text=text, received_at=received_at,
                                         quiet=bool(quiet))
                     for route, event_type, text, received_at, quiet in self._webhook_event_write(_do))

    def settle_webhook_events(self, *, claim_id: str) -> int:
        now = time.time()

        def _do(conn):
            settled = conn.execute(
                """UPDATE webhook_events SET state='settled', text='', claim_id=NULL, owner_pid=NULL,
                       owner_started_at=NULL, updated_at=?, last_error=NULL
                   WHERE state='claimed' AND claim_id=?""", (now, claim_id)).rowcount
            _prune_unlocked(conn, now)
            return settled

        return self._webhook_event_write(_do)

    def release_webhook_events(self, *, claim_id: str, error: str, spend_attempt: bool) -> WebhookEventRelease:
        now = time.time()
        return self._webhook_event_write(lambda conn: _release_unlocked(
            conn, "claim_id=?", (claim_id,), error=error, spend_attempt=spend_attempt, back_off=spend_attempt, now=now))

    def recover_webhook_events(self, *, dead_owners: frozenset[RecordedOwner]) -> tuple[AbandonedWebhookEvents, ...]:
        now = time.time()

        def _do(conn):
            return tuple(
                given_up for owner in dead_owners
                for given_up in _release_unlocked(
                    conn, "owner_pid IS ? AND owner_started_at IS ?", (owner.pid, owner.started_at),
                    error=_LOST_CLAIM_ERROR, spend_attempt=True, back_off=False, now=now).abandoned)

        return self._webhook_event_write(_do)

    def list_webhook_claim_owners(self) -> frozenset[RecordedOwner]:
        rows = self._webhook_event_read(
            "SELECT DISTINCT owner_pid, owner_started_at FROM webhook_events WHERE state='claimed'")
        return frozenset(RecordedOwner(pid=pid, started_at=started_at) for pid, started_at in rows)

    def list_pending_webhook_jobs(self, *, due_only: bool = False, include_quiet: bool = False) -> tuple[str, ...]:
        due, params = (" AND not_before <= ?", (time.time(),)) if due_only else ("", ())
        waking = "" if include_quiet else " AND quiet=0"
        rows = self._webhook_event_read(
            f"SELECT job_ref FROM webhook_events WHERE state='pending'{waking}{due} GROUP BY job_ref ORDER BY MIN(id)", params)
        return tuple(job_ref for (job_ref,) in rows)
