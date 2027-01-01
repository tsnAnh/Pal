from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from disk_storage import reclaim
from disk_storage.holders import Holders, current_holders
from disk_storage.levels import Level
from disk_storage.reclaim import Checkpoint
from tests.disk_storage.conftest import OLD, put

pytestmark = pytest.mark.platforms("posix")

TASKS = "cache/browser-use/workspace"
IRREPLACEABLE = ("state.db", "state.db-wal", "memories/a.md", "workspace/repo/.git/HEAD", "cache/generated/x.png",
                 "bot-desktop/browser-profile/Default/Cookies", "opt/tool/bin", "my-own-folder/notes.txt",
                 "state-snapshots/20260101-000000-before-trip/state.db", "cache/delegation/summary.txt")


def manifest(home: Path) -> dict[str, str]:
    return {name: hashlib.sha256((home / name).read_bytes()).hexdigest() for name in IRREPLACEABLE}


@pytest.mark.parametrize("level", list(Level))
def test_irreplaceable_and_unknown_files_survive_every_level(root, reclaimer, level):
    home = root / "profiles" / "alpha"
    for name in IRREPLACEABLE:
        put(home / name, age=OLD)
    before = manifest(home)
    reclaimer(level=level).run()
    assert manifest(home) == before


def test_old_temporary_files_go_and_recent_ones_stay_per_bot(root, reclaimer):
    old = put(root / "profiles" / "alpha" / TASKS / "old" / "shot.png", 200_000, age=OLD)
    recent = put(root / "profiles" / "beta" / TASKS / "new" / "shot.png")
    result = reclaimer().run()
    assert not old.parent.exists() and recent.exists()
    assert [(row.owner, row.key) for row in result.freed] == [("alpha", "browser_tasks")]
    assert result.bytes >= 200_000


def test_only_the_update_copies_expire(root, reclaimer):
    base = root / "profiles" / "alpha" / "state-snapshots"
    mine = put(base / "20260101-000000-mine" / "state.db", age=OLD)
    update = put(base / "20260101-000000-pre-update" / "state.db", age=OLD)
    reclaimer().run()
    assert mine.exists() and not update.parent.exists()


def test_a_file_opened_after_the_plan_is_put_back(root, reclaimer):
    entry = put(root / "profiles" / "alpha" / TASKS / "old" / "a", age=OLD).parent
    calls = []

    def holders():
        calls.append(1)
        aside = entry.with_name(f".{entry.name}.reclaim-pending")
        return Holders(frozenset({str(aside / "a")}) if aside.exists() else frozenset(), True)

    result = reclaimer(holders=holders).run()
    assert (entry / "a").exists() and not result.freed and len(calls) >= 3


def test_an_incomplete_in_use_check_or_measurement_blocks_deletion(root, reclaimer, monkeypatch):
    entry = put(root / "profiles" / "alpha" / TASKS / "old" / "a", age=OLD)
    assert not reclaimer(holders=lambda: Holders(frozenset(), False)).run().freed
    unread = reclaim.Measurement(10, 1, False)
    monkeypatch.setattr(reclaim, "reclaimable", lambda _path: unread)
    assert not reclaimer().run().freed
    assert entry.exists()


class HiddenFiles:
    def __init__(self, exe):
        self._exe = exe

    def uids(self):
        return SimpleNamespace(real=os.getuid())

    def open_files(self):
        raise RuntimeError("proc_pidinfo(PROC_PIDLISTFDS) 2/2 syscall failed")

    def cwd(self):
        return "/work/project"

    def exe(self):
        return self._exe


@pytest.mark.parametrize(("exe", "complete"), [
    ("/opt/tool/bin/tool", False),
    ("/Applications/Xcode.app/Contents/SharedFrameworks/DVTInstrumentsFoundation.framework/Resources/DTServiceHub", True),
])
def test_a_process_that_hides_its_open_files_blocks_instead_of_crashing(monkeypatch, exe, complete):
    monkeypatch.setattr("psutil.process_iter", lambda _fields: [HiddenFiles(exe)])
    found = current_holders()
    assert found.complete is complete
    assert "/work/project" in found.paths


def test_only_tools_no_install_pins_are_offered_and_a_broken_record_offers_none(root, reclaimer):
    put(root / "tools" / "node-1" / "bin" / "node")
    put(root / "tools" / "node-2" / "bin" / "node")
    record = root / "tools" / "facts.json"
    pinned = {"version": "2", "entry": "node-2", "target": "test", "artifacts": ["a"]}
    record.write_text(json.dumps({"schema": 1, "packages": {"node": pinned}}), encoding="utf-8")

    def offered():
        return [row.path.name for row in reclaimer(level=Level.CRITICAL).plan().candidates if row.key == "pinned_tools"]

    assert offered() == ["node-1"]
    record.write_text("{broken", encoding="utf-8")
    assert offered() == []


def test_links_out_of_the_folder_are_never_followed(root, reclaimer, tmp_path):
    outside = put(tmp_path / "outside" / "precious", age=OLD)
    beta = put(root / "profiles" / "beta" / TASKS / "old" / "b", age=OLD)
    tasks = root / "profiles" / "alpha" / TASKS
    tasks.parent.mkdir(parents=True)
    tasks.symlink_to(outside.parent)
    inner = beta.parent / "link"
    inner.symlink_to(outside.parent)
    os.utime(inner, (1, 1), follow_symlinks=False)
    os.utime(beta.parent, (1, 1))
    reclaimer().run()
    assert outside.exists() and not beta.exists()


def test_a_folder_swapped_for_a_link_after_planning_is_refused(root, reclaimer, tmp_path, nobody):
    entry = put(root / "profiles" / "alpha" / TASKS / "old" / "a", age=OLD).parent
    candidate = reclaimer().plan().candidates[0]
    outside = put(tmp_path / "outside" / "old" / "precious", age=OLD)
    entry.parent.rename(tmp_path / "moved")
    entry.parent.symlink_to(outside.parent.parent)
    with pytest.raises(OSError):
        reclaim.remove_entry(candidate, holders=nobody)
    assert outside.exists()


class Crash(BaseException):
    pass


class CrashAt(Checkpoint):
    def __init__(self, step: str):
        self.step = step

    def reached(self, step: str) -> None:
        if step == self.step:
            raise Crash


@pytest.mark.parametrize("step", ["checked", "set-aside", "doomed", "deleted"])
def test_a_crash_at_any_step_is_finished_or_undone_by_the_next_run(root, reclaimer, step):
    tasks = root / "profiles" / "alpha" / TASKS
    put(tasks / "old" / "a", age=OLD)
    put(tasks / "recent" / "b")
    with pytest.raises(Crash):
        reclaimer(checkpoint=CrashAt(step)).run()
    reclaimer().run()
    assert sorted(path.name for path in tasks.iterdir()) == ["recent"]


def test_an_entry_set_aside_by_a_crash_returns_when_it_is_in_use(root, reclaimer):
    tasks = root / "profiles" / "alpha" / TASKS
    entry = put(tasks / "old" / "a", age=OLD).parent
    with pytest.raises(Crash):
        reclaimer(checkpoint=CrashAt("set-aside")).run()
    reclaimer(holders=lambda: Holders(frozenset({os.path.realpath(entry / "a")}), True)).run()
    assert [path.name for path in tasks.iterdir()] == ["old"]


def test_two_cleaners_never_run_together(root, reclaimer):
    from pm.filesystem import lock_path
    from disk_storage.paths import StoragePaths

    entry = put(root / "profiles" / "alpha" / TASKS / "old" / "a", age=OLD)
    paths = StoragePaths(root)
    paths.prepare()
    held = lock_path(paths.work_lock, timeout=0)
    try:
        assert reclaimer().run().busy and entry.exists()
    finally:
        os.close(held)
    assert not reclaimer().run().busy and not entry.exists()


def test_browser_cache_goes_only_while_the_browser_is_closed(root, reclaimer):
    profile = root / "profiles" / "alpha" / "bot-desktop" / "browser-profile"
    cached = put(profile / "Default" / "Cache" / "data", 100_000)
    cookies = put(profile / "Default" / "Cookies")
    lock = profile / "SingletonLock"
    lock.symlink_to("host-1")
    reclaimer().run()
    assert cached.exists()
    lock.unlink()
    assert reclaimer().run().bytes >= 100_000
    assert cookies.exists() and not cached.exists()


def test_hardlinked_bytes_are_not_claimed_as_freed(root, reclaimer, tmp_path):
    entry = put(root / "profiles" / "alpha" / TASKS / "old" / "a", 1_000_000, age=OLD)
    os.link(entry, tmp_path / "other-name")
    os.utime(entry.parent, (time.time() - OLD,) * 2)
    assert reclaimer().run().bytes < 100_000


def test_temporary_files_still_go_when_the_disk_is_too_full_to_rename(root, reclaimer, monkeypatch):
    import errno

    entry = put(root / "profiles" / "alpha" / TASKS / "old" / "a", age=OLD)
    copy = put(root / "profiles" / "alpha" / "state-snapshots" / "1-pre-update" / "state.db", age=OLD)

    def full(*_args, **_kwargs):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(reclaim.os, "rename", full)
    reclaimer().run()
    assert not entry.exists() and copy.exists()
