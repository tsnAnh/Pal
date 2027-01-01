from __future__ import annotations

import shutil
from pathlib import Path
from typing import Optional

from hermes_constants import get_default_hermes_root, get_hermes_home
from disk_storage.levels import Level, next_level
from disk_storage.paths import existing
from disk_storage.policy import load_policy

_MIB = 1024 * 1024
_SHOWN = {Level.NORMAL: "normal", Level.LOW: "low", Level.HIGH: "low", Level.CRITICAL: "critical"}


def disk_status(path: Optional[Path] = None) -> Optional[dict[str, object]]:
    try:
        target = existing(path or get_hermes_home())
        usage = shutil.disk_usage(target)
        floor = load_policy(get_default_hermes_root()).floor_bytes
    except OSError:
        return None
    used_pct = round(100 * usage.used / usage.total) if usage.total else 0
    return {"level": _SHOWN[next_level(Level.NORMAL, usage.free, floor)], "free_mb": usage.free // _MIB,
            "total_mb": usage.total // _MIB, "used_pct": used_pct}
