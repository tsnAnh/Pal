from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from disk_storage.ledger import promised_bytes
from disk_storage.levels import next_level
from disk_storage.manager import is_cleaning
from disk_storage.measure import free_bytes
from disk_storage.paths import StoragePaths, bot_homes
from disk_storage.policy import Policy, load_policy
from disk_storage.registry import BY_KEY, UNKNOWN_KEY, UNKNOWN_TITLE, UNKNOWN_WHY, Scope
from disk_storage.usage import Usage, UsageRow, read_usage


def _type(row: UsageRow) -> dict[str, Any]:
    known = BY_KEY.get(row.key)
    return {
        "key": row.key,
        "title": known.title if known else UNKNOWN_TITLE,
        "kind": known.kind.value if known else UNKNOWN_KEY,
        "bytes": row.bytes,
        "complete": row.complete,
        "why_kept": known.why_kept if known else UNKNOWN_WHY,
        "can_clean": bool(known and known.reclaims and known.scope is not Scope.EXTERNAL),
    }


def _types(rows: list[UsageRow]) -> list[dict[str, Any]]:
    return [_type(row) for row in sorted(rows, key=lambda row: -row.bytes) if row.bytes or not row.complete]


def _bots(root: Path, usage: Usage, policy: Policy) -> list[dict[str, Any]]:
    measured = {row.owner for row in usage.rows if row.scope == Scope.BOT.value}
    names = sorted(measured | bot_homes(root).keys(), key=lambda name: (-usage.bot_bytes(name), name))
    return [{
        "profile": name,
        "bytes": usage.bot_bytes(name),
        "limit_bytes": policy.bot_limit(name),
        "over_limit": bool(policy.bot_limit(name)) and usage.bot_bytes(name) > policy.bot_limit(name),
        "measured": name in measured,
        "types": _types([row for row in usage.rows if row.owner == name and row.scope == Scope.BOT.value]),
    } for name in names]


def build_report(root: Path, usage: Usage | None = None) -> dict[str, Any]:
    paths = StoragePaths(root)
    usage = usage or read_usage(paths)
    policy = load_policy(root)
    free = free_bytes(root)
    return {
        "level": next_level(usage.level, free, policy.floor_bytes).label,
        "mode": policy.mode.value,
        "free_bytes": free,
        "total_bytes": shutil.disk_usage(root).total,
        "floor_bytes": policy.floor_bytes,
        "promised_bytes": promised_bytes(paths) if paths.ledger_lock.exists() else 0,
        "used_bytes": usage.hermes_bytes,
        "budget_bytes": policy.budget_bytes,
        "measured": bool(usage.rows),
        "complete": usage.complete,
        "measured_at": min((row.at for row in usage.rows), default=None),
        "cleanable_bytes": usage.plan_bytes,
        "cleaning": is_cleaning(root),
        "last_clean_bytes": usage.reclaimed_bytes,
        "last_clean_at": usage.reclaimed_at or None,
        "bots": _bots(root, usage, policy),
        "shared": _types([row for row in usage.rows if row.scope == Scope.SHARED.value]),
        "other_apps": _types([row for row in usage.rows if row.scope == Scope.EXTERNAL.value]),
    }


def grouped(rows) -> list[dict[str, Any]]:
    totals: dict[tuple[str, str], dict[str, Any]] = {}
    for row in rows:
        entry = totals.setdefault((row.owner, row.key), {"profile": row.owner, "key": row.key, "title": row.title, "bytes": 0})
        entry["bytes"] += row.bytes
    return sorted(totals.values(), key=lambda entry: -entry["bytes"])
