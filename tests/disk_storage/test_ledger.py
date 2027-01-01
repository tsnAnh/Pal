from __future__ import annotations

import json
import subprocess
import sys

import pytest

from disk_storage import ledger
from disk_storage.ledger import Shortage, StorageRefused, reserve
from disk_storage.levels import Level, next_level
from disk_storage.paths import StoragePaths
from disk_storage.policy import GB, Mode, parse_policy
from disk_storage.usage import Usage, UsageRow, write_usage
from tests.disk_storage.conftest import policy


@pytest.fixture
def limits(root, monkeypatch):
    def apply(free: int, **changes):
        chosen = policy(mode=Mode.PROTECT, **changes)
        monkeypatch.setattr(ledger, "load_policy", lambda _root: chosen)
        monkeypatch.setattr(ledger, "free_bytes", lambda _path: free)
        return StoragePaths(root)
    return apply


def test_reservations_add_up_and_are_returned(root, limits):
    paths = limits(11 * GB, floor_bytes=4 * GB)
    with reserve("first", 4 * GB, home=root):
        with pytest.raises(StorageRefused) as refused:
            with reserve("second", 3 * GB, home=root):
                pass
        assert refused.value.shortage is Shortage.FREE_SPACE
        assert ledger.promised_bytes(paths) == 4 * GB
    with reserve("third", 6 * GB, home=root):
        pass
    assert ledger.promised_bytes(paths) == 0


def test_a_reservation_dies_with_its_process(root, limits):
    paths = limits(11 * GB, floor_bytes=4 * GB)
    code = ("import os, pathlib, sys; from disk_storage.ledger import _record; from disk_storage.paths import StoragePaths; "
            "root = pathlib.Path(sys.argv[1]); paths = StoragePaths(root); paths.prepare(); "
            "_record(paths, root, 'default', 'killed', 5 << 30); os._exit(9)")
    subprocess.run([sys.executable, "-c", code, str(root)], check=False, timeout=60)
    assert len(list(paths.reservations.iterdir())) == 1
    with reserve("next", 6 * GB, home=root):
        pass
    assert not list(paths.reservations.iterdir())


def test_bot_limit_binds_one_bot_and_not_another(root, limits):
    paths = limits(100 * GB, bot_limit_bytes=5 * GB, bot_limits={"beta": 20 * GB})
    rows = tuple(UsageRow(bot, "workspace", "bot", 5 * GB, 1, True, 1.0) for bot in ("alpha", "beta"))
    write_usage(paths, Usage(rows))
    with pytest.raises(StorageRefused) as refused:
        with reserve("clone", GB, home=root / "profiles" / "alpha"):
            pass
    assert refused.value.shortage is Shortage.BOT_LIMIT
    with reserve("clone", GB, home=root / "profiles" / "beta"):
        pass
    with reserve("compact", GB, home=root / "profiles" / "alpha", temporary=True):
        pass


def test_refusals_hide_paths_and_names(root, limits):
    limits(0, floor_bytes=GB)
    with pytest.raises(StorageRefused) as refused:
        with reserve("clone", GB, home=root):
            pass
    assert str(root) not in str(refused.value) and "Our chat still works" in str(refused.value)


def test_levels_hold_until_space_clearly_recovers():
    floor = 20 * GB
    level = next_level(Level.NORMAL, 19 * GB, floor)
    assert level is Level.CRITICAL
    assert next_level(level, 21 * GB, floor) is Level.CRITICAL
    assert next_level(level, 26 * GB, floor) is Level.HIGH
    assert next_level(level, 60 * GB, floor) is Level.NORMAL


@pytest.mark.parametrize("section", [None, "x", {"mode": "nonsense", "free_floor_gb": "lots", "bot_limits_gb": [1]},
                                     {"free_floor_gb": float("nan"), "budget_gb": -4, "snapshot_days": True}])
def test_bad_settings_protect_and_never_delete(section):
    parsed = parse_policy(section, 228 * GB)
    assert parsed.mode is Mode.PROTECT and not parsed.mode.reclaims
    assert (parsed.floor_bytes, parsed.budget_bytes, parsed.bot_limit("any")) == (20 * GB, 60 * GB, 5 * GB)
    assert parsed.snapshot_days == 14


def test_a_corrupt_reservation_does_not_block_others(root, limits):
    paths = limits(10 * GB)
    paths.prepare()
    (paths.reservations / "bad.json").write_text("{", encoding="utf-8")
    (paths.reservations / "odd.json").write_text(json.dumps({"bytes": 1}), encoding="utf-8")
    with reserve("clone", GB, home=root):
        pass
