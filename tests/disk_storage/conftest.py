from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from disk_storage.holders import Holders
from disk_storage.levels import Level
from disk_storage.policy import GB, Mode, Policy
from disk_storage.reclaim import Reclaimer

OLD = 40 * 86400


@pytest.fixture
def root(tmp_path, monkeypatch) -> Path:
    home = tmp_path / "hermes"
    for bot in (home, home / "profiles" / "alpha", home / "profiles" / "beta"):
        bot.mkdir(parents=True)
        (bot / "config.yaml").write_text("{}\n", encoding="utf-8")
    monkeypatch.setenv("HERMES_HOME", str(home))
    return home


def put(path: Path, size: int = 4096, *, age: float = 0.0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(os.urandom(size))
    if age:
        stamp = time.time() - age
        os.utime(path, (stamp, stamp))
        os.utime(path.parent, (stamp, stamp))
    return path


def policy(**changes) -> Policy:
    values = {"mode": Mode.ENFORCE, "floor_bytes": GB, "budget_bytes": 0, "bot_limit_bytes": 0} | changes
    return Policy(**values)


@pytest.fixture
def nobody():
    return lambda: Holders(frozenset(), True)


@pytest.fixture
def reclaimer(root, tmp_path, nobody):
    def build(**changes) -> Reclaimer:
        values = {"root": root, "policy": policy(), "level": Level.LOW, "account_home": tmp_path / "account",
                  "holders": nobody} | changes
        return Reclaimer(**values)
    return build
