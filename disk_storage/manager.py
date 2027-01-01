from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import logging
import os
import threading
import time
from collections.abc import Iterator
from pathlib import Path

from disk_storage.ledger import promised_bytes
from disk_storage.levels import EXIT_GAP, Level, next_level
from disk_storage.measure import free_bytes
from disk_storage.paths import StoragePaths
from disk_storage.policy import Mode, Policy, load_policy
from disk_storage.reclaim import Reclaimer, Result
from disk_storage.usage import FRESH_SECONDS, Usage, account_home_dir, read_usage, refresh, write_usage

logger = logging.getLogger(__name__)

_STEP_SECONDS = 5.0
_WATCH_SECONDS = 60.0
_ROUTINE_SECONDS = 24 * 3600
_PRESSURE_SECONDS = {Level.LOW: 3600, Level.HIGH: 900, Level.CRITICAL: 300}
_CLOCK_JUMP_SECONDS = 3600.0


class ClockWatch:
    def __init__(self) -> None:
        self._offset = time.time() - time.monotonic()
        self._distrusted_until = 0.0

    def steady(self) -> bool:
        offset, now = time.time() - time.monotonic(), time.monotonic()
        if abs(offset - self._offset) > _CLOCK_JUMP_SECONDS:
            self._distrusted_until = now + _ROUTINE_SECONDS
        self._offset = offset
        return now >= self._distrusted_until


def working_level(usage: Usage, policy: Policy, free: int) -> Level:
    level = next_level(usage.level, free, policy.floor_bytes)
    over_budget = bool(policy.budget_bytes) and usage.hermes_bytes > policy.budget_bytes
    return max(level, Level.HIGH) if over_budget else level


def reclaim_due(usage: Usage, level: Level, now: float) -> bool:
    last = max(usage.reclaimed_at, usage.plan_at)
    if now < last:
        return False
    return now - last >= _PRESSURE_SECONDS.get(level, _ROUTINE_SECONDS)


class StorageManager:
    def __init__(self, root: Path, account_home: Path | None = None):
        self.root = root
        self.paths = StoragePaths(root)
        self._account_home = account_home or account_home_dir()
        self._clock = ClockWatch()
        self._worker: threading.Thread | None = None

    def tick(self) -> None:
        if self._worker is not None and self._worker.is_alive():
            return
        self._worker = threading.Thread(target=self._guarded_step, name="storage-manager", daemon=True)
        self._worker.start()

    def _guarded_step(self) -> None:
        try:
            self.step()
        except Exception:
            logger.exception("Storage check failed; trying again next time")

    def step(self) -> Usage:
        with accounting(self.root, timeout=0) as held:
            return self._step_locked(load_policy(self.root)) if held else read_usage(self.paths)

    def _step_locked(self, policy: Policy) -> Usage:
        before = read_usage(self.paths)
        free = free_bytes(self.root)
        level = next_level(before.level, free, policy.floor_bytes)
        rows = refresh(self.root, before, fresh_seconds=FRESH_SECONDS[level], seconds=_STEP_SECONDS,
                       account_home=self._account_home)
        usage = dataclasses.replace(before, rows=rows, level=level)
        if level is not before.level:
            logger.info("Storage level is now %s with %d bytes free", level.label, free)
        if usage != before:
            write_usage(self.paths, usage)
        measured = usage
        working = working_level(usage, policy, free)
        steady = self._clock.steady()
        if steady and policy.mode is not Mode.OFF and reclaim_due(usage, working, time.time()):
            usage = self._reclaim(usage, policy, working)
        if usage != measured:
            write_usage(self.paths, usage)
        return usage

    def _reclaim(self, usage: Usage, policy: Policy, level: Level) -> Usage:
        reclaimer = Reclaimer(self.root, policy, level, self._account_home)
        if not policy.mode.reclaims:
            plan = reclaimer.plan()
            logger.info("Storage clean-up is off; it would free %d bytes in %d places", plan.bytes, len(plan.candidates))
            return dataclasses.replace(usage, plan_bytes=plan.bytes, plan_at=time.time())
        goal = policy.floor_bytes * 2 * EXIT_GAP

        def enough() -> bool:
            return level is not Level.NORMAL and free_bytes(self.root) - promised_bytes(self.paths) >= goal

        result = reclaimer.run(enough=enough)
        if result.busy:
            return usage
        logger.info("Storage clean-up freed %d bytes in %d places", result.bytes, len(result.freed))
        return after_reclaim(usage, result)


async def watch_storage(root: Path) -> None:
    manager = StorageManager(root)
    while True:
        manager.tick()
        await asyncio.sleep(_WATCH_SECONDS)


def owner_cleaner(root: Path, *, account_home: Path | None = None) -> Reclaimer:
    policy = load_policy(root)
    usage = read_usage(StoragePaths(root))
    level = max(working_level(usage, policy, free_bytes(root)), Level.LOW)
    return Reclaimer(root, policy, level, account_home or account_home_dir())


def clean(root: Path, *, account_home: Path | None = None) -> Result:
    result = owner_cleaner(root, account_home=account_home).run()
    if not result.busy:
        with accounting(root) as held:
            if held:
                paths = StoragePaths(root)
                usage = after_reclaim(read_usage(paths), result)
                write_usage(paths, dataclasses.replace(
                    usage, rows=refresh(root, usage, fresh_seconds=FRESH_SECONDS[Level.NORMAL], account_home=account_home)))
    return result


def after_reclaim(usage: Usage, result: Result) -> Usage:
    changed = {(row.owner, row.key) for row in result.freed}
    rows = tuple(dataclasses.replace(row, at=0.0) if (row.owner, row.key) in changed else row for row in usage.rows)
    return dataclasses.replace(usage, rows=rows, reclaimed_at=time.time(), reclaimed_bytes=result.bytes,
                               plan_bytes=0, plan_at=0.0)


@contextlib.contextmanager
def accounting(root: Path, *, timeout: float = 30.0) -> Iterator[bool]:
    from pm.filesystem import lock_path

    paths = StoragePaths(root)
    paths.prepare()
    descriptor = lock_path(paths.accounting_lock, timeout=timeout)
    try:
        yield descriptor is not None
    finally:
        if descriptor is not None:
            os.close(descriptor)


def is_cleaning(root: Path) -> bool:
    from pm.filesystem import lock_path

    lock = StoragePaths(root).work_lock
    if not lock.exists():
        return False
    descriptor = lock_path(lock, timeout=0)
    if descriptor is None:
        return True
    os.close(descriptor)
    return False


def measured_usage(root: Path, *, fresh_seconds: float) -> Usage:
    paths = StoragePaths(root)
    with accounting(root) as held:
        before = read_usage(paths)
        if not held:
            return before
        usage = dataclasses.replace(before, rows=refresh(root, before, fresh_seconds=fresh_seconds))
        write_usage(paths, usage)
        return usage
