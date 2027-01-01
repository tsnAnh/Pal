from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path

from disk_storage.levels import Level
from disk_storage.measure import Measurement, measure
from disk_storage.paths import StoragePaths, bot_homes
from disk_storage.registry import (
    BOT_CLASSES, EXTERNAL_CLASSES, SHARED_CLASSES, UNKNOWN_KEY, Scope, StorageClass, class_paths, classes_for,
    unknown_paths)

logger = logging.getLogger(__name__)

SHARED_OWNER = ""
EXTERNAL_OWNER = "external"
FRESH_SECONDS = {Level.NORMAL: 6 * 3600, Level.LOW: 3600, Level.HIGH: 1800, Level.CRITICAL: 900}
_FORMAT = 1


@dataclass(frozen=True, slots=True)
class UsageRow:
    owner: str
    key: str
    scope: str
    bytes: int
    files: int
    complete: bool
    at: float


@dataclass(frozen=True, slots=True)
class Usage:
    rows: tuple[UsageRow, ...] = ()
    level: Level = Level.NORMAL
    plan_bytes: int = 0
    plan_at: float = 0.0
    reclaimed_at: float = 0.0
    reclaimed_bytes: int = 0

    @property
    def hermes_bytes(self) -> int:
        return sum(row.bytes for row in self.rows if row.scope != Scope.EXTERNAL.value)

    def bot_bytes(self, bot: str) -> int:
        return sum(row.bytes for row in self.rows if row.owner == bot and row.scope == Scope.BOT.value)

    @property
    def complete(self) -> bool:
        return bool(self.rows) and all(row.complete for row in self.rows)


def _parsed(text: str) -> Usage:
    raw = json.loads(text)
    if raw.get("format") != _FORMAT:
        return Usage()
    return Usage(tuple(UsageRow(**row) for row in raw["rows"]), Level(raw["level"]), int(raw["plan_bytes"]),
                 float(raw["plan_at"]), float(raw["reclaimed_at"]), int(raw["reclaimed_bytes"]))


def read_usage(paths: StoragePaths) -> Usage:
    try:
        return _parsed(paths.usage.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return Usage()
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        logger.warning("Storage usage record is unreadable; measuring again")
        return Usage()


def write_usage(paths: StoragePaths, usage: Usage) -> None:
    from utils.files import atomic_json_write

    body = {"format": _FORMAT, "level": int(usage.level), "plan_bytes": usage.plan_bytes, "plan_at": usage.plan_at,
            "reclaimed_at": usage.reclaimed_at,
            "reclaimed_bytes": usage.reclaimed_bytes, "rows": [asdict(row) for row in usage.rows]}
    try:
        atomic_json_write(paths.usage, body, indent=None, mode=0o600)
    except OSError as exc:
        logger.warning("Storage usage could not be saved: %s", exc)


@dataclass(frozen=True, slots=True)
class _Slot:
    owner: str
    key: str
    scope: Scope
    read: Callable[[set[tuple[int, int]]], Measurement] = field(compare=False)


def _class_reader(row: StorageClass, home: Path, siblings: tuple[StorageClass, ...]):
    def read(links: set[tuple[int, int]]) -> Measurement:
        nested = frozenset(str(path) for other in siblings if other is not row for path in class_paths(other, home))
        return measure(class_paths(row, home), nested, links)
    return read


def _unknown_reader(home: Path, root: Path):
    def read(links: set[tuple[int, int]]) -> Measurement:
        return measure(unknown_paths(home, root), frozenset(), links)
    return read


def account_home_dir() -> Path:
    try:
        import os
        import pwd
        return Path(pwd.getpwuid(os.getuid()).pw_dir)
    except (ImportError, KeyError):
        return Path.home()


def _slots(root: Path, account_home: Path) -> list[_Slot]:
    slots: list[_Slot] = []
    for bot, home in bot_homes(root).items():
        siblings = classes_for(home, root)
        slots += [_Slot(bot, row.key, Scope.BOT, _class_reader(row, home, siblings)) for row in BOT_CLASSES]
        slots.append(_Slot(bot, UNKNOWN_KEY, Scope.BOT, _unknown_reader(home, root)))
    siblings = classes_for(root, root)
    slots += [_Slot(SHARED_OWNER, row.key, Scope.SHARED, _class_reader(row, root, siblings)) for row in SHARED_CLASSES]
    slots += [_Slot(EXTERNAL_OWNER, row.key, Scope.EXTERNAL, _class_reader(row, account_home, EXTERNAL_CLASSES))
              for row in EXTERNAL_CLASSES]
    return slots


def refresh(root: Path, usage: Usage, *, fresh_seconds: float, seconds: float | None = None,
            account_home: Path | None = None, now: Callable[[], float] = time.time) -> tuple[UsageRow, ...]:
    started = time.monotonic()
    previous = {(row.owner, row.key): row for row in usage.rows}
    slots = _slots(root, account_home or account_home_dir())
    slots.sort(key=lambda slot: previous[slot.owner, slot.key].at if (slot.owner, slot.key) in previous else 0.0)
    links: set[tuple[int, int]] = set()
    rows: list[UsageRow] = []
    for slot in slots:
        old = previous.get((slot.owner, slot.key))
        spent = seconds is not None and time.monotonic() - started > seconds
        current = old is not None and 0 <= now() - old.at < fresh_seconds
        if spent or current:
            if old is not None:
                rows.append(old)
            continue
        try:
            found = slot.read(links)
        except OSError as exc:
            logger.debug("Could not measure %s: %s", slot.key, exc)
            found = Measurement(old.bytes if old else 0, old.files if old else 0, False)
        rows.append(UsageRow(slot.owner, slot.key, slot.scope.value, found.bytes, found.files, found.complete, now()))
    return tuple(sorted(rows, key=lambda row: (row.scope, row.owner, row.key)))
