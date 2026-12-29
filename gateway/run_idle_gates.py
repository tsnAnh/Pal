"""Idle gates for the gateway's per-profile pollers (heartbeat restore, handoff watcher, loop wakeup).

Entering ``_profile_runtime_scope`` costs a config.yaml load, a ``.env`` parse, secret hydration and a
terminal-policy build; on a multiplex gateway the pollers paid that per profile per tick with nothing
to do. Each gate answers "does this profile's store hold work?" from the goals-cached store handle with
ONLY the HERMES_HOME contextvar installed. Every gate fails OPEN: an unavailable store, a failing
read or a corrupt row is "cannot prove emptiness", never "idle". An idle answer is kept while the
store's files are unchanged (``StoreIdleGate``), so a poller that asks every 2 s costs a stat per
profile, not a database read.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any, Callable, Optional

from gateway.store_idle_gate import StoreIdleGate

logger = logging.getLogger("gateway.run")


def store_files(profile_home: Path) -> tuple[Path, Path]:
    """The files a commit to *profile_home*'s store moves. SQLite keeps the WAL beside the real file of a linked store."""
    db = Path(profile_home) / "state.db"
    if db.is_symlink():
        db = Path(os.path.realpath(db))
    return db, db.with_name(f"{db.name}-wal")


def _profile_session_db_probe(profile_home: Path) -> Optional[Any]:
    """The goals-cached store handle for *profile_home*; None when unavailable."""
    from hermes_cli.goals.manager import _get_session_db
    from hermes_constants import reset_hermes_home_override, set_hermes_home_override

    token = set_hermes_home_override(str(profile_home))
    try:
        return _get_session_db()
    except Exception:
        logger.debug("session-db probe failed for %s", profile_home, exc_info=True)
        return None
    finally:
        reset_hermes_home_override(token)


def _gate(profile_home: Path, store_has_work: Callable[[Any], bool]) -> bool:
    db = _profile_session_db_probe(profile_home)
    if db is None:
        return True
    try:
        return store_has_work(db)
    except Exception:
        logger.debug("idle probe failed for %s; keeping the full sweep", profile_home, exc_info=True)
        return True


_heartbeat_gate = StoreIdleGate()
_heartbeat_ids_gate = StoreIdleGate()
_loop_gate = StoreIdleGate()
_handoff_gate = StoreIdleGate()


def profile_has_active_heartbeat(profile_home: Path) -> bool:
    from hermes_cli.heartbeat import store_has_active_heartbeat

    return _heartbeat_gate.has_work(Path(profile_home), lambda home: _gate(home, store_has_active_heartbeat))


def profile_active_heartbeat_ids(profile_home: Path) -> Optional[set[str]]:
    """Active heartbeat session IDs in *profile_home*; None when the store cannot prove them (fail open)."""
    from hermes_cli.heartbeat import store_active_heartbeat_ids

    db = _profile_session_db_probe(profile_home)
    if db is None:
        return None
    try:
        return store_active_heartbeat_ids(db)
    except Exception:
        logger.debug("heartbeat id probe failed for %s; keeping the full sweep", profile_home, exc_info=True)
        return None


def profile_has_active_loop(profile_home: Path) -> bool:
    from hermes_cli.loops import store_has_active_loop

    return _loop_gate.has_work(Path(profile_home), lambda home: _gate(home, store_has_active_loop))


def profile_has_pending_handoff(profile_home: Path) -> bool:
    return _handoff_gate.has_work(
        Path(profile_home), lambda home: _gate(home, lambda store: store.coordination.has_pending_handoffs()))


def watched_heartbeat_ids(profile_home: Path) -> Optional[set[str]]:
    """``profile_active_heartbeat_ids`` for the restore poll: a store unchanged since it held none is not read."""
    ids: Optional[set[str]] = set()

    def read(home: Path) -> bool:
        nonlocal ids
        ids = profile_active_heartbeat_ids(home)
        return ids is None or bool(ids)

    _heartbeat_ids_gate.has_work(Path(profile_home), read)
    return ids
