from __future__ import annotations

import contextlib
import logging
import os
import shutil
import stat
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

from agent.runtime_scope import bind_profile_scope
from hermes_constants_scratch import _IDLE, _SCAN_FAILED, subtree_touch_state
from disk_storage import external
from disk_storage.holders import Holders, current_holders
from disk_storage.levels import Level
from disk_storage.measure import Measurement, free_bytes, measure, reclaimable
from disk_storage.paths import StoragePaths, bot_homes
from disk_storage.policy import Policy
from disk_storage.registry import (
    BOT_CLASSES, BY_KEY, EXTERNAL_CLASSES, SHARED_CLASSES, Cleaner, Kind, StorageClass, class_paths)
from disk_storage.usage import EXTERNAL_OWNER, SHARED_OWNER
from storage_space import NO_SPACE_ERRNOS

logger = logging.getLogger(__name__)

_PENDING = ".reclaim-pending"
_DOOMED = ".reclaim"
_DAY = 86400.0


class Checkpoint:
    def reached(self, _step: str) -> None:
        return


@dataclass(frozen=True, slots=True)
class Candidate:
    owner: str
    key: str
    title: str
    path: Path
    home: Path
    bytes: int
    reason: str
    cutoff: float | None = None


@dataclass(frozen=True, slots=True)
class Kept:
    owner: str
    key: str
    title: str
    path: Path
    reason: str


@dataclass(frozen=True, slots=True)
class Freed:
    owner: str
    key: str
    title: str
    bytes: int


@dataclass(slots=True)
class Plan:
    candidates: list[Candidate] = field(default_factory=list)
    kept: list[Kept] = field(default_factory=list)

    @property
    def bytes(self) -> int:
        return sum(row.bytes for row in self.candidates)


@dataclass(slots=True)
class Result:
    freed: list[Freed] = field(default_factory=list)
    kept: list[Kept] = field(default_factory=list)
    busy: bool = False

    @property
    def bytes(self) -> int:
        return sum(row.bytes for row in self.freed)


def _open_parent(home: Path, path: Path) -> int:
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    descriptor = os.open(home.resolve(strict=True), flags)
    try:
        for part in path.parent.relative_to(home).parts:
            child = os.open(part, flags, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
    except BaseException:
        os.close(descriptor)
        raise
    return descriptor


@contextlib.contextmanager
def _parent(home: Path, path: Path) -> Iterator[int]:
    descriptor = _open_parent(home, path)
    try:
        yield descriptor
    finally:
        os.close(descriptor)


def _exists_at(name: str, descriptor: int) -> bool:
    try:
        os.stat(name, dir_fd=descriptor, follow_symlinks=False)
    except FileNotFoundError:
        return False
    return True


def _delete_at(name: str, descriptor: int) -> None:
    if stat.S_ISDIR(os.stat(name, dir_fd=descriptor, follow_symlinks=False).st_mode):
        shutil.rmtree(name, dir_fd=descriptor)
    else:
        os.unlink(name, dir_fd=descriptor)


def _still_wanted(path: Path, cutoff: float | None, holders: Callable[[], Holders]) -> str | None:
    if blocked := holders().blocks(path):
        return blocked
    if cutoff is None:
        return None
    state = subtree_touch_state(path, cutoff)
    if state == _IDLE:
        return None
    return "could not be checked" if state == _SCAN_FAILED else "used recently"


def remove_entry(row: Candidate, *, holders: Callable[[], Holders] = current_holders,
                 checkpoint: Checkpoint | None = None) -> tuple[int, str | None]:
    checkpoint = checkpoint or Checkpoint()
    name = row.path.name
    pending, doomed = f".{name}{_PENDING}", f".{name}{_DOOMED}"
    with _parent(row.home, row.path) as parent:
        if not _exists_at(name, parent):
            return 0, "already gone"
        if _exists_at(pending, parent) or _exists_at(doomed, parent):
            return 0, "an earlier clean-up has not finished"
        if blocked := _still_wanted(row.path, row.cutoff, holders):
            return 0, blocked
        checkpoint.reached("checked")
        touched = os.stat(name, dir_fd=parent, follow_symlinks=False)
        os.rename(name, pending, src_dir_fd=parent, dst_dir_fd=parent)
        checkpoint.reached("set-aside")
        aside = row.path.with_name(pending)
        blocked = _still_wanted(aside, row.cutoff, holders)
        size = reclaimable(aside)
        if not size.complete:
            blocked = blocked or "could not be measured"
        if blocked:
            if _exists_at(name, parent):
                return 0, blocked
            os.rename(pending, name, src_dir_fd=parent, dst_dir_fd=parent)
            os.utime(name, ns=(touched.st_atime_ns, touched.st_mtime_ns), dir_fd=parent, follow_symlinks=False)
            return 0, blocked
        os.rename(pending, doomed, src_dir_fd=parent, dst_dir_fd=parent)
        checkpoint.reached("doomed")
        _delete_at(doomed, parent)
        checkpoint.reached("deleted")
    return size.bytes, None


def remove_in_place(row: Candidate, *, holders: Callable[[], Holders] = current_holders) -> tuple[int, str | None]:
    with _parent(row.home, row.path) as parent:
        if not _exists_at(row.path.name, parent):
            return 0, "already gone"
        size = reclaimable(row.path)
        if not size.complete:
            return 0, "could not be measured"
        if blocked := _still_wanted(row.path, row.cutoff, holders):
            return 0, blocked
        _delete_at(row.path.name, parent)
    return size.bytes, None


def _leftovers(row: StorageClass, home: Path) -> Iterator[Path]:
    if row.cleaner is Cleaner.AGED_ENTRIES:
        folders = class_paths(row, home)
    else:
        parents = {pattern.rpartition("/")[0] for pattern in row.patterns}
        folders = [folder for parent in sorted(parents)
                   for folder in (home.glob(parent) if "*" in parent else [home / parent]) if folder.is_dir()]
    for folder in folders:
        if folder.is_dir() and not folder.is_symlink():
            yield from (child for child in sorted(folder.iterdir())
                        if child.name.startswith(".") and child.name.endswith((_PENDING, _DOOMED)))


def recover(row: StorageClass, home: Path, owner: str) -> list[Freed]:
    freed: list[Freed] = []
    for left in _leftovers(row, home):
        with _parent(home, left) as parent:
            if left.name.endswith(_DOOMED):
                size = reclaimable(left)
                _delete_at(left.name, parent)
                freed.append(Freed(owner, row.key, row.title, size.bytes))
                continue
            original = left.name[1:-len(_PENDING)]
            target = original if not _exists_at(original, parent) else f"{original}-restored-{int(time.time())}"
            os.rename(left.name, target, src_dir_fd=parent, dst_dir_fd=parent)
    return freed


def _aged(row: StorageClass, home: Path, owner: str, days: float, plan: Plan, holders: Holders) -> None:
    cutoff = time.time() - days * _DAY
    for folder in class_paths(row, home):
        if not folder.is_dir():
            continue
        for entry in sorted(folder.iterdir()):
            if entry.name.startswith(".") or entry.is_symlink():
                continue
            if row.entry_suffix and not entry.name.partition(row.entry_suffix)[1]:
                plan.kept.append(Kept(owner, row.key, row.title, entry, "You made this copy yourself."))
                continue
            blocked = _still_wanted(entry, cutoff, lambda: holders)
            size = reclaimable(entry) if blocked is None else Measurement()
            if blocked is None and not size.complete:
                blocked = "could not be measured"
            if blocked:
                plan.kept.append(Kept(owner, row.key, row.title, entry, blocked))
            else:
                plan.candidates.append(Candidate(owner, row.key, row.title, entry, home, size.bytes,
                                                 f"unused for {days:g} days", cutoff))


def _browser_folder(home: Path) -> Path:
    return home / "bot-desktop" / "browser-profile"


def _browser_is_open(home: Path) -> bool:
    from bots.desktop.chrome_profile import browser_may_hold, chrome_running

    folder = _browser_folder(home)
    return browser_may_hold(folder) or chrome_running(folder)


def _browser(row: StorageClass, home: Path, owner: str, plan: Plan, holders: Holders) -> None:
    paths = class_paths(row, home)
    if not paths:
        return
    open_now = _browser_is_open(home)
    for path in paths:
        blocked = "the bot's browser is open" if open_now else holders.blocks(path)
        size = reclaimable(path) if blocked is None else Measurement()
        if blocked is None and not size.complete:
            blocked = "could not be measured"
        if blocked:
            plan.kept.append(Kept(owner, row.key, row.title, path, blocked))
        elif size.bytes:
            plan.candidates.append(Candidate(owner, row.key, row.title, path, home, size.bytes,
                                             "the browser downloads it again"))


@dataclass(frozen=True, slots=True)
class Reclaimer:
    root: Path
    policy: Policy
    level: Level
    account_home: Path
    holders: Callable[[], Holders] = current_holders
    checkpoint: Checkpoint = field(default_factory=Checkpoint)

    def _due(self, row: StorageClass) -> bool:
        return row.reclaims and self.level >= row.level

    def _days(self, row: StorageClass) -> float:
        return float(getattr(self.policy, row.days_setting))

    def plan(self) -> Plan:
        plan, held = Plan(), self.holders()
        for owner, home in bot_homes(self.root).items():
            for row in BOT_CLASSES:
                if not self._due(row):
                    plan.kept += [Kept(owner, row.key, row.title, path, row.why_kept) for path in class_paths(row, home)]
                elif row.cleaner is Cleaner.AGED_ENTRIES:
                    _aged(row, home, owner, self._days(row), plan, held)
                elif row.cleaner is Cleaner.BROWSER_CACHE:
                    _browser(row, home, owner, plan, held)
        for row in SHARED_CLASSES:
            paths = class_paths(row, self.root)
            if not self._due(row):
                plan.kept += [Kept(SHARED_OWNER, row.key, row.title, path, row.why_kept) for path in paths]
                continue
            for path, size, reason in external.shared_candidates(row, self.root, held):
                if size is None:
                    plan.kept.append(Kept(SHARED_OWNER, row.key, row.title, path, reason))
                else:
                    plan.candidates.append(Candidate(SHARED_OWNER, row.key, row.title, path, self.root, size, reason))
        for row in EXTERNAL_CLASSES:
            for path in class_paths(row, self.account_home):
                reason = ("Its own clean-up command runs when space is very low."
                          if row.key in self.policy.external_cleanup else row.why_kept)
                plan.kept.append(Kept(EXTERNAL_OWNER, row.key, row.title, path, reason))
        plan.candidates.sort(key=self._cheapest_first)
        return plan

    @staticmethod
    def _cheapest_first(candidate: Candidate) -> tuple[int, str, str]:
        order = ("tool_results", "browser_tasks", "browser_cache", "pinned_tools", "package_cache", "update_snapshots")
        rank = order.index(candidate.key) if candidate.key in order else len(order)
        return rank, candidate.owner, str(candidate.path)

    def run(self, *, enough: Callable[[], bool] = lambda: False) -> Result:
        from hermes_constants_scratch import _open_prune_log
        from pm.filesystem import lock_path

        paths, result = StoragePaths(self.root), Result()
        paths.prepare()
        descriptor = lock_path(paths.work_lock, timeout=0)
        if descriptor is None:
            result.busy = True
            return result
        audit = _open_prune_log(paths.log)
        try:
            self._recover(result, audit)
            plan = self.plan()
            result.kept = plan.kept
            for candidate in plan.candidates:
                if candidate.key == "pinned_tools" or candidate.key == "package_cache" or enough():
                    continue
                self._remove(candidate, result, audit)
            for key in ("pinned_tools", "package_cache"):
                if any(candidate.key == key for candidate in plan.candidates) and not enough():
                    self._run_shared(key, plan, result, audit)
            if self.level >= Level.HIGH and not enough():
                self._run_external(result, audit)
        finally:
            for handler in audit.handlers:
                handler.close()
            os.close(descriptor)
        return result

    def _recover(self, result: Result, audit: logging.Logger) -> None:
        for owner, home in bot_homes(self.root).items():
            for row in BOT_CLASSES:
                if row.cleaner not in (Cleaner.AGED_ENTRIES, Cleaner.BROWSER_CACHE):
                    continue
                try:
                    with self._quiet_browser(row.key, home) as closed:
                        done = recover(row, home, owner) if closed else []
                except OSError as exc:
                    audit.info("storage: could not finish an earlier clean-up of %s for %r: %s", row.key, owner, exc)
                    continue
                for freed in done:
                    audit.info("storage: finished earlier clean-up class=%s owner=%r bytes=%d", row.key, owner, freed.bytes)
                result.freed += done

    @contextlib.contextmanager
    def _quiet_browser(self, key: str, home: Path) -> Iterator[bool]:
        if key != "browser_cache" or not _browser_folder(home).is_dir():
            yield True
            return
        from browser.launcher import shared_profile_lock

        with bind_profile_scope(home, hydrate_secrets=False), shared_profile_lock(str(_browser_folder(home))):
            yield not _browser_is_open(home)

    def _remove_with_room(self, candidate: Candidate) -> tuple[int, str | None]:
        try:
            return remove_entry(candidate, holders=self.holders, checkpoint=self.checkpoint)
        except OSError as exc:
            if exc.errno not in NO_SPACE_ERRNOS or BY_KEY[candidate.key].kind not in (Kind.CACHE, Kind.TEMPORARY):
                raise
        return remove_in_place(candidate, holders=self.holders)

    def _remove(self, candidate: Candidate, result: Result, audit: logging.Logger) -> None:
        try:
            with self._quiet_browser(candidate.key, candidate.home) as closed:
                size, blocked = self._remove_with_room(candidate) if closed else (0, "the bot's browser is open")
        except OSError as exc:
            size, blocked = 0, f"could not be removed ({exc.strerror or type(exc).__name__})"
        if blocked:
            audit.info("storage: kept %r class=%s owner=%r: %s", str(candidate.path), candidate.key, candidate.owner, blocked)
            result.kept.append(Kept(candidate.owner, candidate.key, candidate.title, candidate.path, blocked))
            return
        audit.info("storage: removed %r class=%s owner=%r reason=%r bytes=%d",
                   str(candidate.path), candidate.key, candidate.owner, candidate.reason, size)
        result.freed.append(Freed(candidate.owner, candidate.key, candidate.title, size))

    def _run_shared(self, key: str, plan: Plan, result: Result, audit: logging.Logger) -> None:
        row = next(item for item in SHARED_CLASSES if item.key == key)
        before = measure(class_paths(row, self.root))
        try:
            external.clean_shared(key, self.root)
        except (OSError, RuntimeError, ValueError) as exc:
            audit.info("storage: clean-up of %s failed: %s", key, exc)
            return
        after = measure(class_paths(row, self.root))
        size = max(0, before.bytes - after.bytes) if before.complete and after.complete else 0
        audit.info("storage: cleaned class=%s owner='' bytes=%d", key, size)
        result.freed.append(Freed(SHARED_OWNER, key, row.title, size))

    def _run_external(self, result: Result, audit: logging.Logger) -> None:
        for row in EXTERNAL_CLASSES:
            if row.key not in self.policy.external_cleanup or not class_paths(row, self.account_home):
                continue
            before = free_bytes(self.account_home)
            outcome = external.run_official(row.command)
            size = max(0, free_bytes(self.account_home) - before)
            audit.info("storage: ran %s: %s bytes=%d", " ".join(row.command), outcome, size)
            if outcome == "ok":
                result.freed.append(Freed(EXTERNAL_OWNER, row.key, row.title, size))
