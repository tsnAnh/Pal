from __future__ import annotations

import os
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from gateway.desk.model import DeskItem
from gateway.desk.store import DB_NAME, DeskStore
from utils.files import mtime_is_racy

Signature = tuple[tuple[int, int] | None, ...]


@dataclass(frozen=True)
class _Seen:
    signature: Signature | None
    revisions: dict[str, int]


def _signature(db_path: str, db_stat: os.stat_result) -> Signature | None:
    if mtime_is_racy(db_stat.st_mtime_ns):
        return None
    try:
        wal = os.stat(f"{db_path}-wal")
    except OSError:
        return (db_stat.st_mtime_ns, db_stat.st_size), None
    if mtime_is_racy(wal.st_mtime_ns):
        return None
    return (db_stat.st_mtime_ns, db_stat.st_size), (wal.st_mtime_ns, wal.st_size)


class DeskFeed:
    def __init__(self) -> None:
        self._seen: dict[Path, _Seen] = {}
        self._db_paths: dict[Path, str] = {}
        self._primed = False

    def changes(self, homes: Iterable[Path]) -> list[tuple[Path, DeskItem]]:
        moved: list[tuple[Path, DeskItem]] = []
        for home in homes:
            db_path = self._db_paths.get(home)
            if db_path is None:
                db_path = self._db_paths[home] = str(home / DB_NAME)
            try:
                db_stat = os.stat(db_path)
            except OSError:
                self._seen.pop(home, None)
                continue
            before = self._seen.get(home)
            signature = _signature(db_path, db_stat)
            if signature is not None and before is not None and before.signature == signature:
                continue
            items = DeskStore(home).listing()
            if self._primed:
                known = before.revisions if before is not None else {}
                moved += [(home, item) for item in items if known.get(item.id) != item.revision]
            self._seen[home] = _Seen(signature, {item.id: item.revision for item in items})
        self._primed = True
        return moved
