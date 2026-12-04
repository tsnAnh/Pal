from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from gateway.initiative.store import Pending
from gateway.reach_policy import Verdict

SETTLE_SECONDS = 90.0
ROUND_GAP_SECONDS = 15 * 60.0
MAX_AGE_SECONDS = 48 * 60 * 60
MAX_PENDING = 60
SILENCING_REASONS = frozenset({"muted", "tier_off", "disabled"})


@dataclass(frozen=True, slots=True)
class Plan:
    batch: tuple[Pending, ...] = ()
    drop: tuple[str, ...] = ()
    wait: str = ""


def _expired(item: Pending, now: float) -> bool:
    return now - item.received_at > MAX_AGE_SECONDS


def _urgent_may_start(verdict: Verdict) -> bool:
    return verdict.reason not in SILENCING_REASONS and verdict.defer_until is None


def plan(pending: Sequence[Pending], *, now: float, normal: Verdict, urgent: Verdict, busy: bool,
         has_chat: bool = True, last_round_at: float = 0.0) -> Plan:
    stale = tuple(item.signal.key for item in pending if _expired(item, now))
    live = [item for item in pending if not _expired(item, now)]
    if normal.reason in SILENCING_REASONS:
        return Plan(drop=tuple(item.signal.key for item in pending))
    if not live:
        return Plan(drop=stale)
    if not has_chat:
        return Plan(drop=stale, wait="no_chat")
    if busy:
        return Plan(drop=stale, wait="owner_busy")
    urgent_items = [item for item in live if item.signal.urgent]
    # The policy's gap counts only what was told; a round that stayed silent cost a full turn too.
    if normal.alert and not urgent_items and now - last_round_at < ROUND_GAP_SECONDS:
        return Plan(drop=stale, wait="recent_round")
    if normal.alert:
        settled = urgent_items or live[0].received_at <= now - SETTLE_SECONDS
        if settled:
            return Plan(batch=tuple(live), drop=stale)
        return Plan(drop=stale, wait="settling")
    if urgent_items and _urgent_may_start(urgent):
        return Plan(batch=tuple(urgent_items), drop=stale)
    return Plan(drop=stale, wait=normal.reason or "held")
