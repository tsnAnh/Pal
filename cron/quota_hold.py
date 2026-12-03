"""Hold a job's fires while a provider's usage window is known to be closed (#89376).

A quota-exhausted provider says when it reopens in one of two typed ways: an explicit
``retry after <N>s`` (Codex 429: the ``AuthError`` from
``hermes_cli.auth_codex._codex_quota_exhausted_error``), or the reset the agent stamped on a
failed turn (``failure_resets_at``, read from the provider's answer where it entered the agent:
a Claude plan limit's "resets 6pm (Zone)", a ``Retry-After`` header), which ``window_failure``
turns into ``ProviderWindowClosed``. When the whole fallback chain is unavailable, re-firing on
cadence is guaranteed to fail identically until the window reopens — every fire is a usage probe
plus a delivered failure alert. The failing
run's alert says the job is held; ``mark_job_run`` then parks ``next_run_at`` at the recovery
boundary (or the first legal occurrence after it, when several fall inside the window) and
stamps ``quota_hold_until`` so the stale-error re-arm
(``cron.jobs._job_is_stale_error_recurring``) does not pull the job back early. A reset that
named only a time of day can be earlier than the real reopening; that fire fails into the
window again, is parked again, and sends no second alert (``hold_repeats_notified``).

Complement to ``cron/unreachable_retry.py``: this one moves ``next_run_at`` out of a known
closed provider window. Any run that reaches the model clears the marker.
"""

from __future__ import annotations

import logging
import math
import re
import time
from datetime import datetime
from typing import Any, Dict, Optional

from cron import extra_fire
from hermes_time import now as _hermes_now, safe_strftime

logger = logging.getLogger("cron.scheduler")

# Persisted while a hold is active: ISO instant the job was parked at.
STATE_KEY = "quota_hold_until"
SCHEDULE_EXPR_KEY = "quota_hold_cron_expr"

# The provider's remaining seconds were measured when the probe ran; by the time the run is
# recorded a little wall clock has passed, so land clearly past the boundary.
HOLD_SLACK_SECONDS = 60

_RETRY_AFTER_RE = re.compile(r"retry after (\d+)s", re.IGNORECASE)

# Below this a reset is a throttle's Retry-After, not a usage window: those keep failing and retrying
# on their own schedule.
USAGE_WINDOW_FLOOR_SECONDS = 600
_WINDOW_FAILURE_REASONS = frozenset({"rate_limit", "billing"})


class ProviderWindowClosed(RuntimeError):
    """A failed turn whose provider said when its usage window reopens (epoch ``resets_at``)."""

    def __init__(self, message: str, *, resets_at: float) -> None:
        super().__init__(message)
        self.resets_at = resets_at


def window_failure(result: dict[str, Any], message: str) -> Optional[ProviderWindowClosed]:
    """The error for a failed turn *result* stamped with a plausible usage-window reset, else None.

    Reads only the structured stamp (``failure_reason`` + ``failure_resets_at``) the turn recorded
    from the provider's answer, never the agent's text."""
    from agent.retry_utils import MAX_RESET_WINDOW_SECONDS

    resets_at = result.get("failure_resets_at")
    if (result.get("failure_reason") not in _WINDOW_FAILURE_REASONS
            or isinstance(resets_at, bool) or not isinstance(resets_at, (int, float))
            or not math.isfinite(resets_at)):
        return None
    if not USAGE_WINDOW_FLOOR_SECONDS <= resets_at - time.time() <= MAX_RESET_WINDOW_SECONDS:
        return None
    return ProviderWindowClosed(message, resets_at=float(resets_at))


def hold_seconds_from_failure(exc: BaseException) -> Optional[float]:
    """Seconds the provider said it will stay closed, or None when *exc* (or anything in its
    cause chain) is neither a ``ProviderWindowClosed`` nor a rate-limited ``AuthError`` carrying a
    wait hint. Anchored on those typed errors, never on arbitrary text, so an unrelated "retry
    after" or "resets 6pm" in an agent's output cannot park a job."""
    from hermes_cli.auth import AuthError, is_rate_limited_auth_error

    seen: set[int] = set()
    cur: Optional[BaseException] = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if isinstance(cur, ProviderWindowClosed):
            remaining = cur.resets_at - time.time()
            return remaining if remaining > 0 else None
        if isinstance(cur, AuthError) and is_rate_limited_auth_error(cur):
            hint = getattr(cur, "retry_after", None)
            if hint is None:
                m = _RETRY_AFTER_RE.search(str(cur))
                hint = float(m.group(1)) if m else None
            return float(hint) if hint is not None and float(hint) > 0 else None
        cur = cur.__cause__ or cur.__context__
    return None


def hold_active(job: dict[str, Any], now: Optional[datetime] = None) -> bool:
    """True while the job is parked inside a provider window (an expired marker is inert)."""
    from cron.jobs import _instant_after, _parse_aware  # late: jobs imports this module's helpers

    until = _parse_aware(job.get(STATE_KEY)) if job.get(STATE_KEY) else None
    return until is not None and _instant_after(until, now or _hermes_now())


def clear_state(job: dict[str, Any]) -> None:
    job.pop(STATE_KEY, None)
    job.pop(SCHEDULE_EXPR_KEY, None)


def is_recovery_fire(job: dict[str, Any], next_run: str) -> bool:
    """True for the exact off-lattice cron fire parked by ``plan_hold``.

    The expression fingerprint keeps a direct ``jobs.json`` schedule edit from inheriting the
    exception: edited schedules must still re-anchor without firing.
    """
    schedule = job.get("schedule") or {}
    return (
        schedule.get("kind") == "cron"
        and job.get(STATE_KEY) == next_run
        and job.get(SCHEDULE_EXPR_KEY) == schedule.get("expr")
    )


def _window_end(hold_seconds: float) -> datetime:
    from cron.jobs import _seconds_after

    return _seconds_after(_hermes_now(), float(hold_seconds) + HOLD_SLACK_SECONDS)


def _recovery_worthwhile(
    job: dict[str, Any], natural_next: datetime, window_end: datetime,
) -> bool:
    """One off-lattice recovery fire, and only for a sparse schedule.

    Bounded: a job already carrying ``quota_hold_until`` IS the recovery fire failing again, so
    it waits for the natural schedule instead of re-parking at every hold boundary (the
    probe-per-window cost the hold exists to prevent). Sparse: the natural occurrence must be at
    least half a cadence period past the boundary — the same half-period rule as
    ``cron.jobs._compute_grace_seconds`` — otherwise the recovery fire is a near-duplicate of the
    natural one (hourly job, hold ending at :58, would fire :58 AND :00).
    """
    from cron.jobs import _elapsed_seconds, _schedule_cadence_seconds

    if job.get(STATE_KEY):
        return False
    cadence = _schedule_cadence_seconds(job.get("schedule") or {})
    return bool(cadence) and _elapsed_seconds(natural_next, window_end) >= cadence / 2


def plan_hold(
    job: dict[str, Any], hold_seconds: float, *, recover_consumed_fire: bool = False,
) -> bool:
    """Called under the jobs lock AFTER ``_advance_after_run`` computed the schedule's natural
    ``next_run_at`` for a failed run. A scheduled sparse cron may retry its consumed fire at the
    recovery boundary; manual runs keep the natural schedule. Otherwise coalesce fires through
    the closed window. Returns True when parked."""
    from cron.jobs import _instant_before, _parse_aware, compute_next_run

    schedule = job.get("schedule") or {}
    kind = schedule.get("kind")
    if kind not in {"cron", "interval"} or job.get("state") == "paused":
        clear_state(job)
        return False
    window_end = _window_end(hold_seconds)
    natural_next = _parse_aware(job.get("next_run_at"))
    blocked = natural_next is None or _instant_before(natural_next, window_end)
    recover = (kind == "cron" and not blocked and recover_consumed_fire
               and _recovery_worthwhile(job, natural_next, window_end))
    if not blocked and not recover:
        clear_state(job)
        return False
    if kind == "cron" and blocked and not extra_fire.queued(job):
        # Coalesce cron occurrences inside the closed window to the first legal instant after it.
        # A queued run-now is not an occurrence: it waits for the boundary, not the next slot.
        parked = compute_next_run(
            schedule, window_end.isoformat(), timezone=job.get("timezone")
        ) or window_end.isoformat()
    else:
        parked = window_end.isoformat()
    if recover:
        # Only the recovery fire is off-lattice; the coalesced instant is a legal occurrence.
        job[SCHEDULE_EXPR_KEY] = schedule.get("expr")
    else:
        job.pop(SCHEDULE_EXPR_KEY, None)
    extra_fire.reschedule(job, parked)
    job[STATE_KEY] = parked
    logger.warning(
        "Job '%s': provider usage window closed for %.0fs — holding fires until %s instead of "
        "failing on every cadence tick",
        job.get("name", job.get("id", "?")), float(hold_seconds), parked)
    return True


def hold_repeats_notified(job: dict[str, Any]) -> bool:
    """True for a scheduled fire that failed into a window its job was already parked for: the
    alert on entering the hold was the one notice for that closed window (a manual run is asked
    for, so it still answers)."""
    return bool(job.get(STATE_KEY) and job.get("_quota_hold_seconds") and job.get("_scheduled_instant"))


def hold_notice(job: dict[str, Any], hold_seconds: Optional[float]) -> str:
    """Line appended to the ONE failure alert delivered on entering the hold, else ""."""
    if not hold_seconds or (job.get("schedule") or {}).get("kind") not in {"cron", "interval"}:
        return ""
    window_end = _window_end(hold_seconds)
    hours = float(hold_seconds) / 3600.0
    return (
        f"\nThe provider's usage window is closed for about {hours:.1f}h. This job is held "
        f"through {safe_strftime(window_end, '%Y-%m-%d %H:%M %Z')} and resumes at the first safe "
        "opportunity afterwards; no further alerts are sent while the provider is unavailable."
    )
