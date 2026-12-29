from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable, Mapping
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path

from hermes_cli.shared_catalog import root_home
from hermes_constants import get_hermes_home, profile_name_for_home
from tools.skill_usage import skill_file_lock
from utils import atomic_json_write

logger = logging.getLogger(__name__)

ROOT_BOT = "default"
VERSION = 1
_lock = threading.RLock()
_cache: dict[str, tuple[tuple[int, int, int], dict[str, BotAccess]]] = {}


class AccessUnreadable(Exception):
    pass


@dataclass(frozen=True, slots=True)
class BotAccess:
    all_apps: bool = False
    allowed: frozenset[str] = frozenset()
    hosted_pending: bool = False

    def allows(self, slug: str) -> bool:
        return self.all_apps or slug in self.allowed


Bots = dict[str, BotAccess]


def record_path() -> Path:
    return root_home() / "bot_mode" / "connector_access.json"


def marker_path() -> Path:
    return root_home() / "bot_mode" / "connector_access.seeded"


def bot_of(home: str | Path | None = None) -> str:
    name = profile_name_for_home(home if home is not None else get_hermes_home())
    if name is None:
        raise AccessUnreadable("this home is not one of the install's bots")
    return name


def _parse_bot(raw: object) -> BotAccess:
    if not isinstance(raw, dict) or set(raw) != {"all_apps", "allowed", "hosted_pending"}:
        raise ValueError("a bot's connector permission has the wrong fields")
    allowed = raw["allowed"]
    if (type(raw["all_apps"]) is not bool or type(raw["hosted_pending"]) is not bool
            or not isinstance(allowed, list) or not all(isinstance(slug, str) for slug in allowed)):
        raise ValueError("a bot's connector permission has the wrong field types")
    return BotAccess(raw["all_apps"], frozenset(allowed), raw["hosted_pending"])


def _parse(text: str) -> Bots:
    data = json.loads(text)
    if not isinstance(data, dict) or data.get("version") != VERSION or not isinstance(data.get("bots"), dict):
        raise ValueError("the connector permission file has the wrong shape")
    return {str(bot): _parse_bot(raw) for bot, raw in data["bots"].items()}


def read() -> Bots:
    path = record_path()
    try:
        stat = path.stat()
        signature = (stat.st_mtime_ns, stat.st_size, stat.st_ino)
        with _lock:
            cached = _cache.get(str(path))
        if cached is not None and cached[0] == signature:
            return dict(cached[1])
        bots = _parse(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise AccessUnreadable(f"the connector permissions could not be read ({type(exc).__name__})") from exc
    with _lock:
        _cache[str(path)] = (signature, bots)
    return dict(bots)


@contextmanager
def exclusive():
    path = record_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with _lock, skill_file_lock(path.with_suffix(".lock")):
        yield


def write(bots: Mapping[str, BotAccess]) -> None:
    rows = {bot: {**asdict(access), "allowed": sorted(access.allowed)} for bot, access in sorted(bots.items())}
    atomic_json_write(record_path(), {"version": VERSION, "bots": rows}, mode=0o600, fsync_dir=True)


def update(change: Callable[[Bots], None]) -> Bots:
    with exclusive():
        bots = read()
        before = dict(bots)
        change(bots)
        if bots != before:
            write(bots)
        return bots


def owner_update(change: Callable[[Bots], None]) -> Bots:
    with exclusive():
        try:
            read()
        except AccessUnreadable as exc:
            if not isinstance(exc.__cause__, (FileNotFoundError, ValueError)):
                raise
            logger.warning("The connector permissions were damaged; every bot starts again with none")
            if record_path().exists():
                record_path().replace(record_path().with_suffix(".damaged"))
            write({})
        return update(change)


def access_of(bots: Mapping[str, BotAccess], bot: str) -> BotAccess:
    return bots.get(bot, BotAccess())
