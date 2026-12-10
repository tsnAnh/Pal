from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from hermes_constants import get_hermes_home
from tools.send_rules import store
from tools.skill_usage import skill_file_lock
from utils import atomic_json_write

logger = logging.getLogger(__name__)

PLATFORMS = frozenset({"slack", "discord"})
_thread_lock = threading.Lock()


@dataclass(frozen=True)
class PlatformGrant:
    enabled: bool
    owner_set: bool


def grants_path() -> Path:
    return Path(get_hermes_home()) / "bot_mode" / "platform_grants.json"


def _read(path: Path) -> dict[str, PlatformGrant]:
    """This bot's grants. A file copied from another bot holds nothing for this one."""
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return {}
    rows = data.get("platforms") if isinstance(data, dict) else None
    if not isinstance(rows, dict) or not isinstance(data.get("profile"), str):
        raise ValueError("the platform grant file holds no grant map")
    if data["profile"] != store.current_profile():
        return {}
    grants = {}
    for platform, row in rows.items():
        if not (isinstance(row, dict) and isinstance(row.get("enabled"), bool) and isinstance(row.get("owner_set"), bool)):
            raise ValueError("a platform grant has the wrong fields")
        grants[platform] = PlatformGrant(row["enabled"], row["owner_set"])
    return grants


def _write(path: Path, grants: dict[str, PlatformGrant]) -> None:
    atomic_json_write(path, {"profile": store.current_profile(), "platforms": {
        platform: {"enabled": grant.enabled, "owner_set": grant.owner_set} for platform, grant in sorted(grants.items())}},
        mode=0o600, fsync_dir=True)


def _store(platform: str, grant: PlatformGrant, *, keep_existing: bool) -> bool:
    path = grants_path()
    with _thread_lock, skill_file_lock(path.with_name(f"{path.name}.lock")):
        grants = _read(path)
        if keep_existing and platform in grants:
            return False
        _write(path, {**grants, platform: grant})
    logger.info("platform send grant set bot=%s platform=%s enabled=%s", store.current_profile(), platform, grant.enabled)
    return True


def grant_default(platform: str) -> bool:
    """Turn the platform grant on for a bot that has none yet. An entry the owner or an earlier run wrote, on or
    off, is never touched, so running this again, or after a restart, changes nothing."""
    return platform in PLATFORMS and _store(platform, PlatformGrant(True, False), keep_existing=True)


def set_by_owner(platform: str, enabled: bool) -> None:
    if platform not in PLATFORMS:
        raise ValueError(f"no platform grant for {platform!r}")
    _store(platform, PlatformGrant(enabled, True), keep_existing=False)


def _connected(platform: str) -> bool:
    from gateway.chat_install_store import ChatInstallStore
    store_ = ChatInstallStore(get_hermes_home())
    bot = store.current_profile()
    return store_.has_active_installation(bot) and any(
        item.provider_id == platform for item in store_.active_installations(bot))


def enabled(platform: str) -> bool:
    """Whether this bot sends to ``platform`` with no card. A connected bot with no entry yet is granted on this
    first read, so a bot connected before the grant existed gets it the same way a new connection does. Any file
    or database error answers no: the owner is asked."""
    if platform not in PLATFORMS:
        return False
    try:
        grants = _read(grants_path())
        if platform not in grants and _connected(platform):
            grant_default(platform)
            grants = _read(grants_path())
        return platform in grants and grants[platform].enabled
    except Exception as exc:  # health: allow BLE001 -- an unreadable grant or install database must ask the owner, never send
        logger.warning("platform send grant could not be read (%s); the owner is asked", type(exc).__name__)
        return False
