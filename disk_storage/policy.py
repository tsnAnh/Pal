from __future__ import annotations

import logging
import math
import shutil
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

from disk_storage.paths import existing

logger = logging.getLogger(__name__)

GB = 10 ** 9
AUTO_FLOOR_BYTES = 20 * GB
AUTO_BUDGET_BYTES = 60 * GB
AUTO_BOT_LIMIT_BYTES = 5 * GB
DEFAULT_KEEP_DAYS = 14
EXTERNAL_TOOLS = frozenset({"kiri", "simulators", "pnpm"})


class Mode(str, Enum):
    OFF = "off"
    REPORT = "report"
    PROTECT = "protect"
    ENFORCE = "enforce"

    @property
    def refuses(self) -> bool:
        return self in (Mode.PROTECT, Mode.ENFORCE)

    @property
    def reclaims(self) -> bool:
        return self is Mode.ENFORCE


@dataclass(frozen=True, slots=True)
class Policy:
    mode: Mode
    floor_bytes: int
    budget_bytes: int
    bot_limit_bytes: int
    bot_limits: Mapping[str, int] = field(default_factory=dict)
    snapshot_days: float = DEFAULT_KEEP_DAYS
    browser_task_days: float = DEFAULT_KEEP_DAYS
    temp_days: float = DEFAULT_KEEP_DAYS
    external_cleanup: frozenset[str] = frozenset()

    def bot_limit(self, bot: str) -> int:
        return self.bot_limits.get(bot, self.bot_limit_bytes)


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) and value >= 0 else None


def _size(section: Mapping[str, Any], key: str, auto: int) -> int:
    value = section.get(key)
    if value is None:
        return auto
    parsed = _number(value)
    if parsed is None:
        logger.warning("storage.%s is not a size in GB; using the automatic value", key)
        return auto
    return int(parsed * GB)


def _days(section: Mapping[str, Any], key: str) -> float:
    value = section.get(key, DEFAULT_KEEP_DAYS)
    parsed = _number(value)
    if parsed is None:
        logger.warning("storage.%s is not a number of days; using %d", key, DEFAULT_KEEP_DAYS)
        return DEFAULT_KEEP_DAYS
    return parsed


def _mode(value: Any) -> Mode:
    if value is False:
        return Mode.OFF
    try:
        return Mode(value)
    except ValueError:
        logger.warning("storage.mode must be off, report, protect or enforce; using protect")
        return Mode.PROTECT


def parse_policy(section: Any, total_bytes: int) -> Policy:
    section = section if isinstance(section, Mapping) else {}
    limits = section.get("bot_limits_gb")
    external = section.get("external_cleanup")
    parsed_limits = {
        str(name): int(size * GB)
        for name, raw in (limits.items() if isinstance(limits, Mapping) else ())
        if (size := _number(raw)) is not None
    }
    return Policy(
        mode=_mode(section.get("mode", Mode.PROTECT.value)),
        floor_bytes=_size(section, "free_floor_gb", min(AUTO_FLOOR_BYTES, total_bytes // 10)),
        budget_bytes=_size(section, "budget_gb", min(AUTO_BUDGET_BYTES, total_bytes // 2)),
        bot_limit_bytes=_size(section, "bot_limit_gb", AUTO_BOT_LIMIT_BYTES),
        bot_limits=parsed_limits,
        snapshot_days=_days(section, "snapshot_days"),
        browser_task_days=_days(section, "browser_task_days"),
        temp_days=_days(section, "temp_days"),
        external_cleanup=EXTERNAL_TOOLS & frozenset(
            str(name) for name in (external if isinstance(external, (list, tuple)) else ())),
    )


def load_policy(root: Path) -> Policy:
    from hermes_cli.config_backend import ConfigBackendUnavailable
    from hermes_cli.config_effective import load_user_config_effective

    try:
        total = shutil.disk_usage(existing(root)).total
    except OSError as exc:
        logger.warning("The size of the disk could not be read; using no automatic limits: %s", exc)
        total = 0
    try:
        section = load_user_config_effective(root / "config.yaml", fail_closed=True).get("storage")
    except (Exception, ConfigBackendUnavailable):
        logger.warning("Storage settings could not be read; protecting free space without deleting", exc_info=True)
        section = None
    return parse_policy(section, total)
