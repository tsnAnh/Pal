"""Suggested cron jobs — proposed automations the user accepts with one tap.

A suggestion is a ready-to-run cron job spec the user accepts (creates the real job) or dismisses
(latched by ``dedup_key`` so it is never re-offered). Every proposal flows through here regardless
of source: ``catalog`` (curated starters), ``blueprint`` (skill ``blueprint:`` blocks, see
``cron/skill_blueprints.py``), ``usage`` (self-improvement review), ``integration`` (connected account), ``bot`` (a routine a bot
offered in a chat, ``cronjob_manage(action='offer')``).
Accepting calls ``cron.jobs.create_job`` with the stored ``job_spec`` — no second job engine;
nothing auto-creates (consent-first). Storage mirrors ``cron/jobs.py`` (atomic replace, 0600).
"""

from __future__ import annotations

import contextlib
import json
import logging
import threading
import uuid
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any, Optional

from cron.jobs_time import oneshot_instant
from hermes_cli.config import FailedConfigRead, load_config_readonly
from hermes_constants import get_hermes_home
from hermes_time import now as _hermes_now
from utils import atomic_json_write

logger = logging.getLogger(__name__)

# Per-profile by design (anchored on get_hermes_home(), see cron/jobs.py). Optional test override;
# production resolves the path at CALL time so multiplexed profile ticks (set_hermes_home_override)
# cannot leak one profile's suggestions into the import-time home.
# Per-profile by design (issue #4707): suggestions live alongside the active profile's cron store. Anchor on
# get_hermes_home() (profile home), not the shared default root. Same pattern as cron/executions.py.
SUGGESTIONS_FILE: Optional[Path] = None

# Protects load->modify->save cycles (the background review fork and the main agent can both write).
_suggestions_lock = threading.Lock()

# Cap pending suggestions so the list never becomes a nag wall; when full, new ones are dropped.
MAX_PENDING = 5

BOT_SOURCE = "bot"
VALID_SOURCES = frozenset({"catalog", "blueprint", "usage", "integration", BOT_SOURCE})
_STATUS_PENDING = "pending"
_STATUS_ACCEPTED = "accepted"
_STATUS_DISMISSED = "dismissed"
_STATUS_EXPIRED = "expired"
OFFER_LIFETIME = timedelta(days=14)
MAX_SETTLED_SHOWN = 100
_STORE_LOCK_TIMEOUT_SECONDS = 10.0

REFUSED_POLICY = "policy"
REFUSED_ALREADY_OFFERED = "already_offered"
REFUSED_FULL = "full"
REFUSED_TURN_USED = "turn_used"


@dataclass(frozen=True)
class SuggestionAnswer:
    suggestion: dict[str, Any]
    status: str
    changed: bool
    job: Optional[dict[str, Any]] = None


class SuggestionExpired(ValueError):
    """The suggestion can no longer be accepted: it waited too long, or its one run time has passed."""


def _current_suggestions_file() -> Path:
    return SUGGESTIONS_FILE or (get_hermes_home().resolve() / "cron" / "suggestions.json")


def _ensure_dir() -> None:
    from cron.jobs import _ensure_cron_dir

    _ensure_cron_dir(_current_suggestions_file().parent)


@contextlib.contextmanager
def _store_lock() -> Iterator[None]:
    """One writer at a time across threads and processes; a lock nobody releases refuses the write."""
    from cron.jobs import _acquire_flock, _release_flock

    with _suggestions_lock:
        _ensure_dir()
        handle = open(_current_suggestions_file().parent / ".suggestions.lock", "a+", encoding="utf-8")
        try:
            if _acquire_flock(handle, _STORE_LOCK_TIMEOUT_SECONDS) is False:
                raise TimeoutError("Suggested automations are busy right now. Try again in a moment.")
            yield
        finally:
            _release_flock(handle)


def _load_raw() -> dict[str, Any]:
    suggestions_file = _current_suggestions_file()
    if not suggestions_file.exists():
        return {"suggestions": []}
    try:
        with open(suggestions_file, "r", encoding="utf-8-sig") as f:
            data = json.load(f)
    except (json.JSONDecodeError, OSError) as e:
        logger.warning("suggestions.json unreadable (%s); starting empty", e)
        return {"suggestions": []}
    if isinstance(data, dict) and isinstance(data.get("suggestions"), list):
        return data
    if isinstance(data, list):
        return {"suggestions": data}
    logger.warning("suggestions.json malformed; starting empty")
    return {"suggestions": []}


def _save_raw(suggestions: list[dict[str, Any]]) -> None:
    _ensure_dir()
    payload = {"suggestions": suggestions, "updated_at": _hermes_now().isoformat()}
    atomic_json_write(_current_suggestions_file(), payload, mode=0o600)


def load_suggestions() -> list[dict[str, Any]]:
    """Return all suggestion records (any status)."""
    return _load_raw().get("suggestions", [])


def _run_time_passed(suggestion: Mapping[str, Any]) -> bool:
    from cron.jobs import ONESHOT_GRACE_SECONDS

    run_at = suggestion.get("run_at")
    instant = oneshot_instant(run_at) if run_at else None
    return instant is not None and instant + timedelta(seconds=ONESHOT_GRACE_SECONDS) < _hermes_now()


def suggestion_status(suggestion: Mapping[str, Any]) -> str:
    """The status a reader sees: a bot's offer nobody answered in time reads ``expired``."""
    status = str(suggestion.get("status") or "")
    if status != _STATUS_PENDING or suggestion.get("source") != BOT_SOURCE:
        return status
    created = oneshot_instant(suggestion.get("created_at"))
    too_old = created is not None and created + OFFER_LIFETIME < _hermes_now()
    return _STATUS_EXPIRED if too_old or _run_time_passed(suggestion) else status


def _pending(suggestions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [s for s in suggestions if suggestion_status(s) == _STATUS_PENDING]


def list_pending() -> list[dict[str, Any]]:
    """Return pending suggestions in creation order (oldest first)."""
    return _pending(load_suggestions())


_PROACTIVE_OFF = frozenset({"off", "false", "0", "no"})
_PROACTIVE_ON = frozenset({"on", "true", "1", "yes"})


def suggestion_policy() -> str:
    """The current profile's ``cron.proactive`` as ``on`` / ``off`` / ``unavailable``.

    Unset means on (the default). A value that is neither on nor off (or a ``cron`` key that is not a
    mapping) is ``unavailable``: nothing proactive is offered until it resolves. So is a config.yaml that
    cannot be read with no last good copy to fall back on: its defaults are no answer from the user."""
    config = load_config_readonly()
    if isinstance(config, FailedConfigRead) and getattr(config, "fallback", None) == "defaults":
        return "unavailable"
    cron_cfg = config.get("cron")
    if cron_cfg is None:
        return "on"
    if not isinstance(cron_cfg, dict):
        return "unavailable"
    value = cron_cfg.get("proactive")
    value = "on" if value is None else str(value).strip().lower()
    return "off" if value in _PROACTIVE_OFF else "on" if value in _PROACTIVE_ON else "unavailable"


def try_add_suggestion(
    *, title: str, description: str, source: str, job_spec: dict[str, Any], dedup_key: str,
    requested: bool = False, details: Optional[Mapping[str, Any]] = None, turn_id: str = "",
) -> tuple[Optional[dict[str, Any]], Optional[str]]:
    """Register a pending suggestion: ``(record, None)``, or ``(None, REFUSED_*)`` when skipped.

    Skipped when the same ``dedup_key`` was already decided on or is still pending (never re-offer,
    never duplicate), the pending list is full (``MAX_PENDING``), ``turn_id`` already made one, or it
    was not ``requested`` by the user and the profile being written to is not ``on``
    (:func:`suggestion_policy`, read here at the write so an allow seen under another profile never
    lands in this one). ``job_spec`` is passed straight to ``cron.jobs.create_job`` on accept;
    ``details`` are extra stored fields (what a bot's offer shows)."""
    if source not in VALID_SOURCES:
        raise ValueError(f"unknown suggestion source: {source!r}")
    if not title.strip() or not dedup_key.strip():
        raise ValueError("title and dedup_key are required")
    if not requested and (policy := suggestion_policy()) != "on":
        logger.info("Suggestion %r not offered: cron.proactive is %s for this profile", title, policy)
        return None, REFUSED_POLICY

    with _store_lock():
        suggestions = _load_raw().get("suggestions", [])
        same = [s for s in suggestions if s.get("dedup_key") == dedup_key.strip()]
        if any(suggestion_status(s) in (_STATUS_DISMISSED, _STATUS_ACCEPTED, _STATUS_PENDING) for s in same):
            return None, REFUSED_ALREADY_OFFERED
        if turn_id and any(s.get("turn_id") == turn_id for s in suggestions):
            return None, REFUSED_TURN_USED
        if len(_pending(suggestions)) >= MAX_PENDING:
            logger.info("Suggestion backlog full (%d); dropping %r", MAX_PENDING, title)
            return None, REFUSED_FULL

        record = {
            **(details or {}),
            "id": uuid.uuid4().hex[:12],
            "title": title.strip(),
            "description": description.strip(),
            "source": source,
            "job_spec": job_spec,
            "dedup_key": dedup_key.strip(),
            "status": _STATUS_PENDING,
            "created_at": _hermes_now().isoformat(),
            **({"turn_id": turn_id} if turn_id else {}),
        }
        _save_raw([s for s in suggestions if s not in same] + [record])
    if source != BOT_SOURCE:
        _offer_to_reach(record)
    return record, None


def add_suggestion(
    *, title: str, description: str, source: str, job_spec: dict[str, Any], dedup_key: str,
    requested: bool = False,
) -> Optional[dict[str, Any]]:
    """:func:`try_add_suggestion` for a caller that only needs the record, or None when skipped."""
    return try_add_suggestion(title=title, description=description, source=source, job_spec=job_spec,
                              dedup_key=dedup_key, requested=requested)[0]


def _offer_to_reach(record: dict[str, Any]) -> None:
    try:
        from gateway import reach
        reach.offer_threadsafe(get_hermes_home(), reach.Offer(
            producer_key=f"suggestion:{record['id']}", domain="suggestions", kind=reach.OfferKind.SUGGEST,
            consent=reach.Consent.INITIATED, title=record["title"], body=record["description"]), wait=False)
    except Exception:
        logger.warning("Could not offer suggestion %s to the user", record["id"], exc_info=True)


def get_suggestion(ref: str) -> Optional[dict[str, Any]]:
    """Resolve a suggestion by id, 1-based pending index, or exact (case-insensitive) title."""
    return _find(load_suggestions(), ref)


def _find(suggestions: list[dict[str, Any]], ref: str) -> Optional[dict[str, Any]]:
    for s in suggestions:
        if s.get("id") == ref:
            return s
    if ref.isdigit():
        pending = _pending(suggestions)
        idx = int(ref) - 1
        if 0 <= idx < len(pending):
            return pending[idx]
    for s in suggestions:
        if s.get("title", "").lower() == ref.lower():
            return s
    return None


def answer_suggestion(
    ref: str, *, accept: bool, origin: Optional[dict[str, Any]] = None,
) -> Optional[SuggestionAnswer]:
    """Settle a suggestion once. None when *ref* names none.

    The first answer stands: a later one returns it with ``changed=False`` and creates nothing. The job
    takes the suggestion's id, so an accept cut off after the job was saved finds that job and never makes
    a second. A job that cannot be created raises ValueError and leaves the suggestion pending."""
    with _store_lock():
        suggestions = load_suggestions()
        s = _find(suggestions, ref)
        if s is None:
            return None
        status = suggestion_status(s)
        if status in (_STATUS_ACCEPTED, _STATUS_DISMISSED):
            return SuggestionAnswer(s, status, False, _created_job(s) if status == _STATUS_ACCEPTED else None)
        if not accept:
            _settle(suggestions, s, _STATUS_DISMISSED)
            return SuggestionAnswer(s, _STATUS_DISMISSED, True)
        if (job := _created_job(s)) is None:
            if status == _STATUS_EXPIRED:
                raise SuggestionExpired(
                    "The time this was meant for has passed, so it was not scheduled." if _run_time_passed(s)
                    else "This offer has expired, so it was not scheduled.")
            job = _create_job_from(suggestions, s, origin)
        _settle(suggestions, s, _STATUS_ACCEPTED, job_id=job["id"], first_run_at=job.get("next_run_at"))
        return SuggestionAnswer(s, _STATUS_ACCEPTED, True, job)


def _created_job(suggestion: Mapping[str, Any]) -> Optional[dict[str, Any]]:
    from cron.jobs import get_job

    return get_job(str(suggestion.get("job_id") or suggestion["id"]))


def _settle(suggestions: list[dict[str, Any]], suggestion: dict[str, Any], status: str, **fields: Any) -> None:
    suggestion.update(status=status, resolved_at=_hermes_now().isoformat(), **fields)
    _save_raw(suggestions)


def _create_job_from(
    suggestions: list[dict[str, Any]], suggestion: dict[str, Any], origin: Optional[dict[str, Any]],
) -> dict[str, Any]:
    from cron.scheduler import (
        CronSchedulerRegistrationError, create_job_with_scheduler_registration,
    )

    spec = {"created_by": "suggestion", **(suggestion.get("job_spec") or {})}
    if origin is not None and "origin" not in spec:
        spec["origin"] = origin
    try:
        return create_job_with_scheduler_registration(**spec, _job_id=suggestion["id"])
    except CronSchedulerRegistrationError as exc:
        # The job is already durable: resolve the suggestion so a retry cannot create a second copy.
        _settle(suggestions, suggestion, _STATUS_ACCEPTED, job_id=exc.job["id"])
        raise


def dismiss_suggestion(ref: str) -> bool:
    """Dismiss a suggestion (latched — never re-offered for its dedup_key). False when *ref* names none
    or it was already accepted."""
    answer = answer_suggestion(ref, accept=False)
    return answer is not None and answer.status == _STATUS_DISMISSED


def accept_suggestion(ref: str, *, origin: Optional[dict[str, Any]] = None) -> Optional[dict[str, Any]]:
    """Accept a suggestion: create the real cron job from its ``job_spec``. Returns the job (on a repeated
    accept, the one the first accept created), or None if not found, dismissed or since removed.
    ``origin`` (platform/chat) is merged so "origin" delivery routes back to the chat where the user
    accepted."""
    answer = answer_suggestion(ref, accept=True, origin=origin)
    return answer.job if answer is not None else None


def suggestion_view(suggestion: Mapping[str, Any]) -> dict[str, Any]:
    """What a client shows for one suggestion, computed from the job it would create."""
    status = suggestion_status(suggestion)
    fields = {key: suggestion.get(key) for key in ("title", "when", "task", "sends_to")}
    if status == _STATUS_PENDING:
        fields = {**fields, **_job_fields(suggestion)}
    return {"id": suggestion["id"], **fields, "created_at": suggestion.get("created_at"), "status": status,
            "session_id": suggestion.get("session_id"), "source": suggestion.get("source"),
            "job_id": suggestion.get("job_id"), "tool_call_id": suggestion.get("tool_call_id"),
            "first_run_at": suggestion.get("first_run_at")}


def _job_fields(suggestion: Mapping[str, Any]) -> dict[str, str]:
    from cron.jobs import normalize_repeat_value, parse_schedule
    from cron.offer_text import offer_fields, offer_sends_to, offer_task

    spec = suggestion.get("job_spec") or {}
    try:
        schedule = parse_schedule(str(spec.get("schedule") or ""), timezone=spec.get("timezone"))
    except ValueError:  # a skill's blueprint may name a schedule nothing can parse; accepting it says why
        return {"when": str(spec.get("schedule") or ""), "task": offer_task(spec), "sends_to": offer_sends_to(spec)}
    return offer_fields({
        **spec, "name": spec.get("name") or suggestion["title"], "schedule": schedule,
        "schedule_display": schedule.get("display"), "repeat": {"times": normalize_repeat_value(spec.get("repeat"))}})


def pending_views() -> list[dict[str, Any]]:
    """Every pending suggestion as :func:`suggestion_view`, oldest first."""
    return [suggestion_view(s) for s in list_pending()]


def offer_views(session_id: str = "") -> list[dict[str, Any]]:
    shown = [s for s in load_suggestions() if not session_id or s.get("session_id") == session_id]
    settled = [s["id"] for s in shown if s.get("source") == BOT_SOURCE and suggestion_status(s) != _STATUS_PENDING]
    kept = {s["id"] for s in _pending(shown)}.union(settled[-MAX_SETTLED_SHOWN:])
    return [suggestion_view(s) for s in shown if s["id"] in kept]


def _is_spent(suggestion: Mapping[str, Any]) -> bool:
    status = suggestion_status(suggestion)
    return status == _STATUS_EXPIRED or (status == _STATUS_ACCEPTED and suggestion.get("source") != BOT_SOURCE)


def clear_resolved() -> int:
    """Drop ACCEPTED and expired records from disk (they served their purpose once the job exists); dismissed
    records, and a bot's accepted offers, are RETAINED for their dedup_key. Returns the count removed."""
    with _store_lock():
        suggestions = _load_raw().get("suggestions", [])
        kept = [s for s in suggestions if not _is_spent(s)]
        removed = len(suggestions) - len(kept)
        if removed:
            _save_raw(kept)
        return removed
