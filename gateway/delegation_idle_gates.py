from __future__ import annotations

import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

from gateway.store_idle_gate import StoreIdleGate

_auto_resume_gate = StoreIdleGate()
_orphan_sweep_gate = StoreIdleGate()
_waiting_jobs_gate = StoreIdleGate()


def _ledger_holds(home: Path, holds: Callable[[Any], Any]) -> bool:
    from persistence import PersistenceError
    from persistence_assembly import open_persistence_reader, profile_scope, store_exists

    if not store_exists(profile_scope(home=home)):
        return False
    try:
        with open_persistence_reader(home) as store:
            return bool(holds(store.coordination))
    except (PersistenceError, sqlite3.Error, OSError):
        return True


def _auto_resume_work(home: Path) -> bool:
    return _ledger_holds(home, lambda ledger: ledger.list_auto_resume_candidates())


def _orphan_work(home: Path) -> bool:
    return _ledger_holds(
        home, lambda ledger: ledger.has_replayable_completions() or ledger.list_inflight_delegations()
        or ledger.list_inflight_subagents())


def _waiting_jobs(home: Path) -> bool:
    return _ledger_holds(home, lambda ledger: any(row.state == "queued" for row in ledger.list_inflight_delegations()))


def profile_has_waiting_jobs(home: Path) -> bool:
    return _waiting_jobs_gate.has_work(Path(home), _waiting_jobs)


def profile_has_auto_resume_work(home: Path) -> bool:
    return _auto_resume_gate.has_work(Path(home), _auto_resume_work)


def profile_has_orphan_sweep_work(home: Path) -> bool:
    return _orphan_sweep_gate.has_work(Path(home), _orphan_work)
