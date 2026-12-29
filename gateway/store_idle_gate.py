from __future__ import annotations

import os
import time
from collections.abc import Callable
from pathlib import Path

DEFAULT_REVALIDATE_SECONDS = 300.0


def _stat_signature(path: str) -> tuple[int, int, int] | None:
    try:
        stat = os.stat(path)
    except OSError:
        return None
    return stat.st_mtime_ns, stat.st_size, stat.st_ino


def _store_signature(db_path: str) -> tuple | None:
    main = _stat_signature(db_path)
    if main is None:
        return None
    return main, _stat_signature(db_path + "-wal")


class StoreIdleGate:
    def __init__(self, *, revalidate_seconds: float = DEFAULT_REVALIDATE_SECONDS,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._revalidate_seconds, self._clock = revalidate_seconds, clock
        self._store_paths: dict[Path, str | None] = {}
        self._idle: dict[Path, tuple[tuple, float]] = {}

    def has_work(self, profile_home: Path, probe: Callable[[Path], bool]) -> bool:
        db_path = self._store_path(profile_home)
        signature = None if db_path is None else _store_signature(db_path)
        known = self._idle.get(profile_home)
        if (signature is not None and known is not None and known[0] == signature
                and self._clock() - known[1] < self._revalidate_seconds):
            return False
        busy = probe(profile_home)
        settled = signature is not None and signature == (None if db_path is None else _store_signature(db_path))
        if busy or not settled:
            self._idle.pop(profile_home, None)
        else:
            self._idle[profile_home] = (signature, self._clock())
        return busy

    def _store_path(self, profile_home: Path) -> str | None:
        if profile_home not in self._store_paths:
            from persistence_assembly import profile_scope, store_location
            try:
                location = store_location(profile_scope(home=profile_home))
                self._store_paths[profile_home] = None if location is None else os.path.realpath(location)
            except (OSError, ValueError):
                self._store_paths[profile_home] = None
        return self._store_paths[profile_home]

