from __future__ import annotations

import logging
import os
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any

from agent.runtime_scope import bind_state, scope_for_profile
from cron import suggestions
from cron.jobs import ONESHOT_GRACE_SECONDS
from cron.jobs_time import oneshot_instant
from cron.scheduler import CronSchedulerRegistrationError
from tui_gateway.contracts.cron_offers import CronOfferRefusal, CronOfferStatus

logger = logging.getLogger(__name__)

PROACTIVE_KEY = "cron.proactive"
_STORE_PATH = ("cron", "suggestions.json")
_STANDING = {
    CronOfferStatus.accepted.value: CronOfferRefusal.already_accepted,
    CronOfferStatus.dismissed.value: CronOfferRefusal.already_dismissed,
}


def list_offers(session_id: str, *, include_settled: bool = False) -> dict[str, Any]:
    if include_settled:
        offers = suggestions.offer_views(session_id)
    else:
        offers = [offer for offer in suggestions.pending_views()
                  if not session_id or offer["session_id"] == session_id]
    return {"offers": offers, "enabled": offers_enabled()}


def offers_enabled() -> bool:
    return suggestions.suggestion_policy() == "on"


def _refused(reason: CronOfferRefusal, status: str | None = None, job_id: str | None = None) -> dict[str, Any]:
    return {"ok": False, "reason": reason.value, "status": status, "job_id": job_id}


def answer_offer(offer_id: str, *, accept: bool) -> dict[str, Any]:
    if not any(record.get("id") == offer_id for record in suggestions.load_suggestions()):
        return _refused(CronOfferRefusal.not_found)
    try:
        answer = suggestions.answer_suggestion(offer_id, accept=accept)
    except suggestions.SuggestionExpired:
        return _refused(CronOfferRefusal.expired, CronOfferStatus.expired.value)
    except ValueError as exc:
        logger.warning("offered routine %s could not be created (%s)", offer_id, type(exc).__name__)
        return _refused(CronOfferRefusal.invalid_job, CronOfferStatus.pending.value)
    except CronSchedulerRegistrationError as exc:
        logger.warning("offered routine %s was saved without its first run", offer_id, exc_info=True)
        return _refused(CronOfferRefusal.not_scheduled, CronOfferStatus.accepted.value, exc.job["id"])
    except TimeoutError:
        return _refused(CronOfferRefusal.busy)
    except OSError as exc:
        logger.warning("offered routine %s could not be answered (%s)", offer_id, type(exc).__name__)
        return _refused(CronOfferRefusal.unavailable)
    if answer is None:
        return _refused(CronOfferRefusal.not_found)
    job_id = answer.job["id"] if answer.job is not None else None
    if not answer.changed:
        return {**_refused(_STANDING[answer.status], answer.status, job_id),
                "first_run_at": answer.suggestion.get("first_run_at")}
    first_run_at = answer.job.get("next_run_at") if answer.job is not None else None
    return {"ok": True, "status": answer.status, "job_id": job_id, "reason": None, "first_run_at": first_run_at}


def store_path(home: Path) -> str:
    return os.path.join(str(home), *_STORE_PATH)


def _expires_at(record: Mapping[str, Any]) -> float | None:
    if record.get("source") != suggestions.BOT_SOURCE or suggestions.suggestion_status(record) != "pending":
        return None
    limits = ((record.get("created_at"), suggestions.OFFER_LIFETIME),
              (record.get("run_at"), timedelta(seconds=ONESHOT_GRACE_SECONDS)))
    ends = [(instant + life).timestamp() for value, life in limits
            if value and (instant := oneshot_instant(value)) is not None]
    return min(ends, default=None)


Signature = tuple[int, int, int]


@dataclass(frozen=True)
class OfferMove:
    home: Path
    offers: list[dict[str, Any]]


@dataclass
class _Seen:
    signature: Signature | None = None
    records: list[dict[str, Any]] = field(default_factory=list)
    statuses: dict[str, str] = field(default_factory=dict)


def _signature(path: str) -> Signature | None:
    try:
        stat = os.stat(path)
    except OSError:
        return None
    return stat.st_mtime_ns, stat.st_size, stat.st_ino


def _records(home: Path) -> list[dict[str, Any]]:
    with bind_state(scope_for_profile(home), secrets={}, terminal=False):
        return suggestions.load_suggestions()


class OfferFeed:
    """The offers whose status moved since the last look, per home. A home's first look only records what is there."""

    def __init__(self) -> None:
        self._seen: dict[Path, _Seen] = {}

    def changes(self, homes: Iterable[Path]) -> list[OfferMove]:
        moves = []
        for home in homes:
            known = self._seen.get(home)
            seen = known or _Seen()
            signature = _signature(store_path(home))
            if signature != seen.signature:
                seen.signature, seen.records = signature, _records(home) if signature is not None else []
            statuses = {record["id"]: suggestions.suggestion_status(record) for record in seen.records}
            moved = [{"id": record["id"], "status": statuses[record["id"]], "session_id": record.get("session_id")}
                     for record in seen.records if seen.statuses.get(record["id"]) != statuses[record["id"]]]
            seen.statuses, self._seen[home] = statuses, seen
            if moved and known is not None:
                moves.append(OfferMove(home, moved))
        return moves

    def next_expiry(self) -> float | None:
        """When, on the monotonic clock, the first waiting offer runs out."""
        ends = [end for seen in self._seen.values() for record in seen.records
                if (end := _expires_at(record)) is not None]
        return time.monotonic() + max(0.0, min(ends) - time.time()) + 1.0 if ends else None
