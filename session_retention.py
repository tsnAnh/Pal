"""Post-commit work of the session delete, prune and archive verbs, and the automatic archive and prune passes, over the persistence contracts.

A delete or prune verb returns the ids it removed; its caller runs ``after_sessions_removed`` right after the verb commits: the ``on_session_delete`` plugin hook, then retired-media collection, then transcript-file removal. An archive that hid rows runs ``emit_session_deleted`` with ``reason="archive"``. The plugin dispatch, the media release and the spillover reference scan are application services, imported where they run.
"""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

from hermes_startup_watchdog import report_startup_progress
from persistence.authority.admissions import SETTLED_RESULT_PRUNE_BATCH, SETTLED_RESULT_PRUNE_BUDGET_S, SettledResultPrune
from persistence.core.admin import AdminUnsupported, StoreAdmin
from persistence.core.artifacts import SessionArtifacts
from persistence.core.identity import SessionId
from persistence.housekeeping.maintenance import AUTO_PRUNE_STALE_OPEN_SOURCES, PruneCriteria

# caplog tests pin the "hermes_state" logger name.
logger = logging.getLogger("hermes_state")

#: The automatic VACUUM runs only when more than this fraction of the store's pages is free.
AUTO_VACUUM_MIN_FREELIST_RATIO = 0.25

SETTLED_RESULT_PRUNE_PAUSE_S = 0.05

SETTLED_RESULT_PRUNE_MAX_BATCHES = 500

SETTLED_RESULT_PRUNE_KEY = "last_settled_result_prune"

AUTO_PRUNE_KEY = "last_auto_prune"

CRON_RUN_PRUNE_KEY = "last_cron_run_prune"

CRON_RUN_SOURCE = "cron"


def emit_session_deleted(store_home, deleted_ids, *, reason, primary=None, sessions_dir=None):
    """Fire ``on_session_delete`` after a committed delete or deliberate archive.

    Call right after the write commits (before follow-up cleanup that can raise), with the ids it removed or, for ``reason="archive"``, hid. *primary* is the session the caller asked for; without it the first id stands in (bulk sweeps). ``deleted_ids`` rides along when more than one row went. Dispatch runs under the store's own profile home *store_home*, so a process touching another profile's store reaches THAT profile's plugins. Late-bound and fail-open: never breaks the delete.
    """
    ids = sorted({sid for sid in (deleted_ids or ()) if isinstance(sid, str) and sid})
    if not ids:
        return
    try:
        from hermes_cli.lifecycle import invoke_hook
        from hermes_constants import (
            get_hermes_home, profile_name_for_home, reset_hermes_home_override, set_hermes_home_override,
        )

        home = os.path.abspath(os.fspath(store_home))
        profile = profile_name_for_home(home)
        payload: dict = {"session_id": primary if primary in ids else ids[0], "reason": reason, "profile": profile}
        if len(ids) > 1:
            payload["deleted_ids"] = ids
        if sessions_dir is not None:
            payload["sessions_dir"] = str(sessions_dir)
        rebind = profile is not None and os.path.realpath(home) != os.path.realpath(get_hermes_home())
        # health: allow HX016 -- main's on_session_delete dispatch binds the store's whole profile, as it does at the pin
        token = set_hermes_home_override(home) if rebind else None
        try:
            invoke_hook("on_session_delete", **payload)
        finally:
            if token is not None:
                reset_hermes_home_override(token)
    except Exception:
        logger.warning("on_session_delete dispatch failed", exc_info=True)


def remove_session_files(sessions_dir: Optional[Path], session_ids: Sequence[str]) -> None:
    """Remove each id's ``<id>.json``/``.jsonl``, the legacy ``session_<id>.json`` snapshot, and gateway ``request_dump_<id>_*.json``, listing the directory once for the whole batch; OSError is swallowed so a filesystem hiccup never blocks a store operation. Every historical writer name is swept because a deleted session's snapshot can carry plaintext secrets."""
    if sessions_dir is not None:
        SessionArtifacts(Path(sessions_dir)).remove_for(SessionId(sid) for sid in session_ids)


def collect_retired_spillover(store, store_home) -> None:
    """Unlink retired archives (spillover, and the proactive prune's originals) no surviving message references (a branch or compression sibling sharing the pointer keeps it until it dies too), then drop the collected candidates. A candidate is a spillover basename or a ``cache/pruned/<name>`` reference. A collected prune original also retires the spills it links to. Unknown reference set for a directory: keep its files and candidates."""
    from session_rules.media import PRUNED_SUBDIR, SPILLOVER_SUBDIR
    from tools.results import referenced_spillover_names, spills_linked_from
    by_dir: dict[str, list[tuple[Optional[str], str]]] = {PRUNED_SUBDIR: [], SPILLOVER_SUBDIR: []}  # originals first: they link to spills
    for key, ref in store.admissions.retired_candidates("spillover"):
        subdir, name = (PRUNED_SUBDIR, ref[len(PRUNED_SUBDIR) + 1:]) if ref.startswith(PRUNED_SUBDIR + "/") else (SPILLOVER_SUBDIR, ref)
        by_dir[subdir].append((key, name))
    done = []
    for subdir, rows in by_dir.items():
        archive_dir = Path(store_home) / subdir
        if not rows:
            continue
        if (referenced := referenced_spillover_names(archive_dir)) is None:
            continue
        for key, name in rows:
            try:
                if name not in referenced:
                    linked = spills_linked_from(archive_dir / name) if subdir == PRUNED_SUBDIR else ()
                    (archive_dir / name).unlink(missing_ok=True)
                    by_dir[SPILLOVER_SUBDIR].extend((None, spill) for spill in linked)
            except OSError:
                continue  # stays a candidate for the next delete/prune pass
            if key is not None:
                done.append(key)
    if done:
        store.admissions.drop_retired_candidates(done)


def collect_retired_media(store, store_home) -> None:
    """Release retired media candidates no admission or retained transcript row owns, and drop the candidates whose file is gone; spillover candidates first. Synchronous store reads and writes: async callers run it off the event loop."""
    from gateway.session_ingress_media import release_unheld_media
    collect_retired_spillover(store, store_home)
    rows = store.admissions.retired_candidates("media")
    if rows:
        release_unheld_media(store, [reference for _key, reference in rows])
        gone = [key for key, reference in rows if not Path(reference["path"]).exists()]
        if gone:
            store.admissions.drop_retired_candidates(gone)


def after_sessions_removed(store, store_home, removed_ids: Sequence[str], *, reason: str, primary: Optional[str] = None,
                           sessions_dir: Optional[Path] = None) -> None:
    """The work a delete or prune runs after its write commits, in order: the plugin hook over *removed_ids*, retired-media collection (also when nothing was removed), then the transcript files of every removed id under *sessions_dir*."""
    try:
        emit_session_deleted(store_home, removed_ids, reason=reason, primary=primary, sessions_dir=sessions_dir)
        collect_retired_media(store, store_home)
    finally:
        if removed_ids:
            remove_session_files(sessions_dir, removed_ids)


def _finish_prune(store, store_home, sessions_dir, ids):
    try:
        after_sessions_removed(store, store_home, ids, reason="prune", sessions_dir=sessions_dir)
    except Exception as exc:
        exc.__dict__["committed_ids"] = ids
        raise


def prune_with_cleanup(store, store_home, sessions_dir, *args, **kwargs):
    """Finish committed batches even when a later write fails; retry cannot rediscover them."""
    try:
        outcome = store.maintenance.prune_sessions(*args, **kwargs)
    except BaseException as exc:
        if committed := getattr(exc, "committed_ids", ()):
            try:
                _finish_prune(store, store_home, sessions_dir, committed)
            except Exception as cleanup_error:  # health: allow BLE001 -- preserve the original prune error
                logger.warning("Cleanup after partial session prune failed: %s", cleanup_error)
        raise
    _finish_prune(store, store_home, sessions_dir, outcome.deleted_ids)
    return outcome


def archive_sessions(store, store_home, older_than_days: Optional[float] = None, source: Optional[str] = None, *,
                     criteria: PruneCriteria = PruneCriteria()) -> int:
    """Bulk soft-hide with the prune filter surface, archiving each match's lineage as a unit; idempotent. Returns the matches. Unarchived rows only unless ``criteria.archived`` says otherwise. A lineage is matched through its TIP only: an old compression ancestor never qualifies on its own age, or the fan-out would hide an open, recently active continuation."""
    criteria = replace(criteria, archived=False if criteria.archived is None else criteria.archived, lineage_tips_only=True)
    rows = store.maintenance.list_prune_candidates(older_than_days, source, criteria=criteria)
    for row in rows:
        change = store.sessions.set_archived(row.session_id, True)
        emit_session_deleted(store_home, change.archived_ids, reason="archive", primary=row.session_id)
    return len(rows)


def run_auto_archive(store, idle_days: float = 3, min_interval_hours: int = 24, exclude_pinned: bool = True) -> dict[str, Any]:
    """Idempotent, non-destructive auto-archive of sessions idle for ``idle_days``; the ``last_auto_archive`` state key gates runs within ``min_interval_hours``. Never raises."""
    result: dict[str, Any] = {"skipped": False, "archived": 0}
    try:
        now = time.time()
        try:
            last = float(store.state_meta.get("last_auto_archive") or 0.0)
        except (TypeError, ValueError):
            last = 0.0  # corrupt meta; treat as no prior run
        if last and now - last < min_interval_hours * 3600:
            result["skipped"] = True
            return result
        # Startup-watchdog lease: the archive sweep is I/O-bound (near-zero CPU),
        # which the watchdog's CPU fallback misreads as a parked deadlock.
        # No-op when the watchdog is not armed; never raises.
        report_startup_progress(900.0, phase="state_db_auto_archive")
        ids = () if idle_days is None else store.maintenance.list_idle_archive_candidates(idle_days, exclude_pinned=exclude_pinned)
        for session_id in ids:
            # Sweep provenance: a later compression/resume of this lineage un-hides it.
            store.maintenance.auto_archive_lineage(session_id)
        archived = result["archived"] = len(ids)
        # Record even a zero-archive run so we don't re-sweep every call.
        store.state_meta.set("last_auto_archive", str(now))
        if archived > 0:
            logger.info(
                "state.db auto-archive: archived %d session(s) idle >= %s days", archived, idle_days,
            )
    except Exception as exc:  # health: allow BLE001 -- the automatic archive never raises; the error rides in the result
        logger.warning("state.db auto-archive failed: %s", exc)
        result["error"] = str(exc)
    return result


def _seconds_since(now: float, raw) -> Optional[float]:
    """Age of a state key timestamp; None when unset or corrupt (= no prior run)."""
    try:
        return now - float(raw) if raw else None
    except (TypeError, ValueError):
        return None


def settled_result_retention_pass(
    prune: Callable[..., SettledResultPrune], *, get_meta: Callable[[str], Optional[str]], set_meta: Callable[[str, str], Any],
    min_interval_hours: int = 24, batch: int = SETTLED_RESULT_PRUNE_BATCH, budget_s: float = SETTLED_RESULT_PRUNE_BUDGET_S,
    pause_s: float = SETTLED_RESULT_PRUNE_PAUSE_S,
    max_batches: int = SETTLED_RESULT_PRUNE_MAX_BATCHES, clock: Callable[[], float] = time.time,
    sleep: Callable[[float], Any] = time.sleep,
) -> dict[str, Any]:
    result: dict[str, Any] = {"skipped": False, "stamped": 0, "pruned": 0, "batches": 0, "complete": False}
    try:
        now = clock()
        since = _seconds_since(now, get_meta(SETTLED_RESULT_PRUNE_KEY))
        if since is not None and since < min_interval_hours * 3600:
            result["skipped"] = True
            return result
        while result["batches"] < max_batches:
            report_startup_progress(900.0, phase="state_db_settled_results")
            step = prune(batch=batch, now=now, budget_s=budget_s)
            result["batches"] += 1
            result["stamped"] += step.stamped
            result["pruned"] += step.pruned
            if not step.more:
                result["complete"] = True
                break
            sleep(pause_s)
        if result["complete"]:
            set_meta(SETTLED_RESULT_PRUNE_KEY, str(now))
        if result["stamped"] or result["pruned"]:
            logger.info("state.db settled results: stamped %d, removed %d past the retry horizon in %d batch(es)%s",
                        result["stamped"], result["pruned"], result["batches"], "" if result["complete"] else " (more next pass)")
    except Exception as exc:  # health: allow BLE001 -- retention never blocks the gateway; the error rides in the result
        logger.warning("state.db settled-result retention failed: %s", exc)
        result["error"] = str(exc)
    return result


def run_settled_admission_retention(store, **options: Any) -> dict[str, Any]:
    return settled_result_retention_pass(
        store.admissions.prune_settled_results, get_meta=store.state_meta.get, set_meta=store.state_meta.set, **options)


@dataclass(frozen=True, slots=True)
class RetentionPass:
    """One automatic prune: ended sessions of ``source`` (every source when None) inactive for ``retention_days``, gated by its own state key; stale open rows of ``stale_open_sources`` are closed after it."""

    retention_days: int
    gate_key: str = AUTO_PRUNE_KEY
    source: Optional[str] = None
    stale_open_sources: tuple[str, ...] = AUTO_PRUNE_STALE_OPEN_SOURCES


_warned_cron_retention: set[str] = set()


def parse_cron_retention_days(raw: Any) -> int:
    """The ``sessions.cron_retention_days`` setting as whole days; 0 is off. Absent or null is off; a negative, text, fractional or boolean value is off with one warning per distinct value, never a wider delete."""
    if raw is None:
        return 0
    if isinstance(raw, int) and not isinstance(raw, bool) and raw >= 0:
        return raw
    if (text := repr(raw)) not in _warned_cron_retention:
        _warned_cron_retention.add(text)
        logger.warning(
            "state.db scheduled-run retention disabled: sessions.cron_retention_days=%s is outside the allowed "
            "range (a whole number of days >= 0, 0 = off)", text)
    return 0


def _retention_passes(auto_prune: bool, retention_days: Optional[int], cron_days: int) -> tuple[RetentionPass, ...]:
    """The passes one run executes: the all-sources pass when *auto_prune* is on and *retention_days* is valid, and the scheduled-run pass at the shorter of the two bounds unless the all-sources pass already reaches that far."""
    passes: list[RetentionPass] = []
    if auto_prune:
        if retention_days is None or retention_days < 0:
            # A negative retention would build a future cutoff and match every ended
            # session; auto_prune=false is the disable switch, not a negative bound.
            logger.warning(
                "state.db auto-maintenance skipped: sessions.retention_days=%r is outside the allowed "
                "range (a whole number of days >= 0); set sessions.auto_prune: false to disable pruning",
                retention_days)
        else:
            passes.append(RetentionPass(retention_days))
    if cron_days > 0 and not any(p.retention_days <= cron_days for p in passes):
        passes.append(RetentionPass(
            cron_days, gate_key=CRON_RUN_PRUNE_KEY, source=CRON_RUN_SOURCE, stale_open_sources=(CRON_RUN_SOURCE,)))
    return tuple(passes)


@dataclass(frozen=True, slots=True)
class RetentionCounts:
    pruned: int
    closed: int
    reaped: int
    incomplete: bool


def _run_retention_pass(store, retention: RetentionPass, *, store_home, media_root: str, sessions_dir: Optional[Path]) -> RetentionCounts:
    """Prune, reap empty open rows, then sweep one pass. Orphans closed after the prune get a full retention window."""
    # Startup-watchdog leases: each long step is I/O-bound (near-zero CPU), which the
    # watchdog's CPU fallback misreads as a parked deadlock; the lease is renewed per step.
    report_startup_progress(900.0, phase="state_db_auto_prune")
    outcome = prune_with_cleanup(store, store_home, sessions_dir, older_than_days=retention.retention_days,
                                 source=retention.source, exclude_active_write_guards=True, media_root=media_root)
    reaped = _reap_stale_open_empty(store, store_home, sessions_dir, media_root) if retention.source is None else 0
    report_startup_progress(900.0, phase="state_db_auto_sweep")
    closed = store.maintenance.sweep_orphaned_sessions(
        max_idle_seconds=float(retention.retention_days) * 86400.0,
        sources=retention.stale_open_sources, exclude_pinned=True,
        respect_gateway_heartbeats=False,  # state-owned lifecycles, not gateway heartbeats
    )
    return RetentionCounts(outcome.count, len(closed), reaped, bool(outcome.incomplete))


def _reap_stale_open_empty(store, store_home, sessions_dir: Optional[Path], media_root: str) -> int:
    """Delete untitled, message-less open rows of fire-driven sources outright, isolated so a failing reap never starves the sweep or the throttle stamp."""
    report_startup_progress(900.0, phase="state_db_auto_open_empty_reap")
    try:
        reaped = store.maintenance.prune_stale_open_empty_sessions(media_root=media_root)
    except Exception as exc:  # health: allow BLE001 -- a failing reap never blocks the sweep
        reaped = getattr(exc, "committed_ids", ())
        logger.warning("state.db stale open-empty reap failed: %s", exc)
    if reaped:
        logger.info("state.db auto-maintenance: deleted %d stale open empty session(s)", len(reaped))
        try:
            _finish_prune(store, store_home, sessions_dir, reaped)
        except Exception as exc:  # health: allow BLE001 -- cleanup must not block the orphan sweep
            logger.warning("state.db stale open-empty reap failed: %s", exc)
    return len(reaped)


def _vacuum_after_prune(store, admin, result: dict[str, Any], now: float, *, store_home, min_vacuum_interval_days: int, min_vacuum_freelist_ratio: float) -> None:
    """VACUUM only if the time throttle passed AND the freelist ratio passed: it holds an exclusive lock for a full rewrite."""
    since_vacuum = _seconds_since(now, store.state_meta.get("last_vacuum"))
    if since_vacuum is not None and since_vacuum < min_vacuum_interval_days * 86400:
        return
    result["freelist_ratio"] = ratio = admin.freelist_ratio()
    # VACUUM retires the store generation another writer still holds, which every agent
    # then refuses turns in: automatic maintenance only ever SKIPS while a holder exists.
    holders = admin.vacuum_blockers()
    if holders:
        result["vacuum_skipped_holders"] = len(holders)
        logger.debug(
            "state.db auto-maintenance: skipping VACUUM, %d other process(es) hold the "
            "store or a WAL sidecar (%s)",
            len(holders), ", ".join(f"{pid}:{target}" for pid, target in holders[:3]))
    elif ratio is None or ratio > min_vacuum_freelist_ratio:
        try:
            # VACUUM rewrites every page with ~zero CPU: renew the lease here so
            # a multi-minute rewrite on a large store never outlives the clamp.
            report_startup_progress(900.0, phase="state_db_auto_vacuum")
            from disk_storage.ledger import reserve  # health: allow PLC0415 -- neutral modules import services at run time only
            from disk_storage.measure import compaction_bytes  # health: allow PLC0415 -- neutral modules import services at run time only
            needed = compaction_bytes(Path(store_home) / "state.db")
            with reserve("compact chats", needed, home=Path(store_home), temporary=True):
                admin.vacuum()
            result["vacuumed"] = True
            store.state_meta.set("last_vacuum", str(now))
        except Exception as exc:  # health: allow BLE001 -- a failed VACUUM leaves the prune result standing
            logger.warning("state.db VACUUM failed: %s", exc)
    else:
        logger.debug("state.db auto-maintenance: skipping VACUUM, only "
                     "%.1f%% of pages reclaimable (threshold %.0f%%)",
                     ratio * 100.0, min_vacuum_freelist_ratio * 100.0)


def _log_retention_pass(retention: RetentionPass, counts: RetentionCounts, vacuumed: bool) -> None:
    if not (counts.closed or counts.pruned or counts.reaped):
        return
    scope = "" if retention.source is None else f"{retention.source} "
    logger.info("state.db auto-maintenance: closed %d stale open %ssession(s), pruned %d %ssession(s) inactive for %d days%s",
                counts.closed, scope, counts.pruned, scope, retention.retention_days, " + VACUUM" if vacuumed else "")


def run_auto_prune_and_vacuum(
    store, admin: StoreAdmin | AdminUnsupported | None, *, store_home, media_root: str, retention_days: int = 90, min_interval_hours: int = 24, vacuum: bool = True,
    sessions_dir: Optional[Path] = None, min_vacuum_interval_days: int = 30,
    min_vacuum_freelist_ratio: float = AUTO_VACUUM_MIN_FREELIST_RATIO, auto_prune: bool = True, cron_retention_days: int = 0,
) -> dict[str, Any]:
    """Idempotent startup auto-maintenance (never raises): prune inactive sessions, reap stale open state-owned rows, optional VACUUM.

    With *auto_prune*, only a completed regular prune stamps ``last_auto_prune`` to start the ``min_interval_hours`` throttle. Stale-open reconciliation: cron, kanban, subagent and one-shot CLI rows never set ``ended_at`` when their process dies and prune only deletes ended rows, so after pruning, open rows from ``AUTO_PRUNE_STALE_OPEN_SOURCES`` older than ``retention_days`` are closed (``startup_orphan_reap``); they stay resumable and age from their close. Untitled, message-less open rows of the fire-driven subset ``STALE_OPEN_EMPTY_SOURCES`` hold nothing to resume, so they are deleted outright once ``STALE_OPEN_EMPTY_MIN_AGE`` old and equally idle (``reaped_open_empty``) instead of waiting out the sweep. Transcript files of pruned sessions under *sessions_dir* are removed in the same sweep. Messaging and UI sources are never touched here.

    A positive *cron_retention_days* (see :func:`parse_cron_retention_days`) adds a second pass over ended ``cron`` sessions alone, gated by its own ``last_cron_run_prune`` key and independent of *auto_prune*, at the shorter of the two bounds; its stale open ``cron`` rows are closed the same way. Both passes share one lock and at most one VACUUM, taken after the last prune.

    *admin* is the store's physical admin handle, or ``AdminUnsupported`` (or None) when the backend has none. With it, the pass holds the auto-maintenance lock (held elsewhere: skipped) and may VACUUM: only when rows were freed, ``min_vacuum_interval_days`` passed since ``last_vacuum``, no other holder blocks it and the freelist ratio is above ``min_vacuum_freelist_ratio``. Without it, the lock and VACUUM steps are skipped. Returns ``{"skipped", "pruned", "reaped_open_empty", "closed", "vacuumed"}`` plus ``"freelist_ratio"`` when a VACUUM was considered, ``"vacuum_skipped_holders"`` when holders blocked it and ``"error"`` on failure.
    """
    result: dict[str, Any] = {"skipped": False, "pruned": 0, "reaped_open_empty": 0, "closed": 0, "vacuumed": False}
    passes = _retention_passes(auto_prune, retention_days, cron_retention_days)
    if not passes:
        result["skipped"] = True
        return result
    if isinstance(admin, AdminUnsupported):
        admin = None
    maintenance_lock = None
    if admin is not None:
        maintenance_lock = admin.try_acquire_auto_maintenance_lock()
        if maintenance_lock is None:
            result["skipped"] = True
            return result
    try:
        now = time.time()
        due = [p for p in passes if not (
            (since := _seconds_since(now, store.state_meta.get(p.gate_key))) is not None and since < min_interval_hours * 3600)]
        if not due:
            result["skipped"] = True
            return result
        counts = []
        for p in due:
            try:
                counts.append(_run_retention_pass(
                    store, p, store_home=store_home, media_root=media_root, sessions_dir=sessions_dir))
            except Exception as exc:
                result["pruned"] += len(getattr(exc, "committed_ids", ()))
                raise
        result["pruned"] = pruned = sum(count.pruned for count in counts)
        result["reaped_open_empty"] = reaped = sum(count.reaped for count in counts)
        result["closed"] = sum(count.closed for count in counts)
        if admin is not None and vacuum and pruned + reaped > 0:
            _vacuum_after_prune(store, admin, result, now, store_home=store_home, min_vacuum_interval_days=min_vacuum_interval_days,
                                min_vacuum_freelist_ratio=min_vacuum_freelist_ratio)
        # Throttle completed passes, including empty ones, but not a deferred batch or cleanup.
        for p, count in zip(due, counts):
            if not count.incomplete:
                store.state_meta.set(p.gate_key, str(now))
            _log_retention_pass(p, count, result["vacuumed"])
    except Exception as exc:  # health: allow BLE001 -- maintenance never blocks startup; the error rides in the result
        # Maintenance must never block startup.
        logger.warning("state.db auto-maintenance failed: %s", exc)
        result["error"] = str(exc)
    finally:
        if maintenance_lock is not None:
            admin.release_auto_maintenance_lock(maintenance_lock)
    return result
