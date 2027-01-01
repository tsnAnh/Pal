from __future__ import annotations

import os

import pytest

from disk_storage.levels import Level
from disk_storage.manager import ClockWatch, StorageManager
from disk_storage.paths import StoragePaths
from disk_storage.registry import ALL_CLASSES, Cleaner, Kind
from disk_storage.usage import Usage, read_usage, refresh
from tests.disk_storage.conftest import OLD, put

pytestmark = pytest.mark.platforms("posix")


def by_key(rows, owner):
    return {row.key: row for row in rows if row.owner == owner}


def test_every_byte_is_counted_once_under_its_own_bot(root, tmp_path):
    alpha = root / "profiles" / "alpha"
    put(alpha / "workspace" / "a", 300_000)
    put(alpha / "bot-desktop" / "browser-profile" / "Default" / "Cache" / "c", 200_000)
    put(alpha / "bot-desktop" / "browser-profile" / "Default" / "Cookies", 100_000)
    put(alpha / "mystery" / "m", 50_000)
    put(alpha / "cache" / "odd" / "o", 50_000)
    os.link(alpha / "workspace" / "a", alpha / "workspace" / "again")
    rows = refresh(root, Usage(), fresh_seconds=0, account_home=tmp_path / "account")
    mine = by_key(rows, "alpha")
    assert 300_000 <= mine["workspace"].bytes < 400_000
    assert 200_000 <= mine["browser_cache"].bytes < 250_000
    assert 100_000 <= mine["browser_logins"].bytes < 150_000
    assert mine["unknown"].bytes >= 100_000
    assert by_key(rows, "beta")["workspace"].bytes == 0 == by_key(rows, "default")["workspace"].bytes


def test_only_rebuildable_kinds_have_a_cleaner():
    for row in ALL_CLASSES:
        if row.kind is Kind.IRREPLACEABLE:
            assert row.cleaner in (Cleaner.NONE, Cleaner.EXISTING), row.key


def test_report_mode_plans_and_enforce_mode_deletes(root, tmp_path, monkeypatch):
    monkeypatch.setattr("disk_storage.holders._held_by", lambda _process: (set(), True))
    entry = put(root / "profiles" / "alpha" / "cache" / "web" / "page.md", 100_000, age=OLD)
    manager = StorageManager(root, tmp_path / "account")
    planned = manager.step()
    assert entry.exists() and planned.plan_bytes >= 100_000
    (root / "config.yaml").write_text("storage:\n  mode: enforce\n", encoding="utf-8")
    paths = StoragePaths(root)
    paths.usage.unlink()
    done = StorageManager(root, tmp_path / "account").step()
    assert not entry.exists() and done.reclaimed_bytes >= 100_000
    assert read_usage(paths).reclaimed_at > 0


def test_a_failed_clean_up_keeps_the_measurements(root, tmp_path, monkeypatch):
    put(root / "profiles" / "alpha" / "cache" / "web" / "page.md", 100_000, age=OLD)
    manager = StorageManager(root, tmp_path / "account")

    def broken(*_):
        raise RuntimeError("scan failed")

    monkeypatch.setattr(manager, "_reclaim", broken)
    with pytest.raises(RuntimeError):
        manager.step()
    assert read_usage(StoragePaths(root)).rows


def test_a_clock_jump_pauses_clean_up(monkeypatch):
    from disk_storage import manager

    now = [1000.0, 50.0]
    monkeypatch.setattr(manager.time, "time", lambda: now[0])
    monkeypatch.setattr(manager.time, "monotonic", lambda: now[1])
    watch = ClockWatch()
    assert watch.steady()
    now[0] += 30 * 86400
    assert not watch.steady()
    now[0] += 60
    now[1] += 60
    assert not watch.steady()


def test_an_unreadable_record_is_measured_again(root):
    paths = StoragePaths(root)
    paths.prepare()
    paths.usage.write_text("{broken", encoding="utf-8")
    assert read_usage(paths) == Usage() and read_usage(paths).level is Level.NORMAL
