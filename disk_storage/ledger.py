from __future__ import annotations

import contextlib
import json
import logging
import os
import socket
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from disk_storage.measure import free_bytes
from disk_storage.paths import StoragePaths, bot_name_for, existing
from disk_storage.policy import Policy, load_policy

logger = logging.getLogger(__name__)

_LOCK_TIMEOUT_SECONDS = 10.0
_FOREIGN_HOST_EXPIRY_SECONDS = 6 * 3600
_SUFFIX = ".json"
_CHAT_HEADROOM_BYTES = 64 << 20
_CHAT_HEADROOM_SHARE = 20

REFUSAL_TEXT = ("This computer is low on space, so I can't start this now. Our chat still works. "
                "You can free up space in Settings > Storage, or ask me what is using it.")
BOT_LIMIT_TEXT = ("I have used all the space set aside for me, so I can't start this now. Our chat still works. "
                  "You can free up space or raise my limit in Settings > Storage.")
BUDGET_TEXT = ("Your bots have used all the space set aside for them, so I can't start this now. Our chat still works. "
               "You can free up space in Settings > Storage, or ask me what is using it.")


class Shortage(str, Enum):
    FREE_SPACE = "free_space"
    BUDGET = "budget"
    BOT_LIMIT = "bot_limit"
    UNAVAILABLE = "unavailable"


_TEXT = {Shortage.BUDGET: BUDGET_TEXT, Shortage.BOT_LIMIT: BOT_LIMIT_TEXT}


class StorageRefused(RuntimeError):
    def __init__(self, shortage: Shortage, purpose: str, needed: int):
        self.shortage, self.purpose, self.needed = shortage, purpose, needed
        super().__init__(_TEXT.get(shortage, REFUSAL_TEXT))

    @property
    def command_line_text(self) -> str:
        return (f"There is not enough space left for this ({self.purpose}). Run `hermes storage` to see what is using it, "
                "or `hermes storage clean` to free some.")


@dataclass(frozen=True, slots=True)
class Reservation:
    path: Path
    bytes: int
    bot: str
    device: int


def _own_identity() -> tuple[int, float]:
    import psutil
    from hermes_cli.process_identity import process_birth

    return os.getpid(), process_birth(psutil.Process())


def _owner_is_gone(row: dict) -> bool:
    import psutil
    from hermes_cli.process_identity import process_birth

    if row.get("host") != socket.gethostname():
        return time.time() - float(row.get("at", 0)) > _FOREIGN_HOST_EXPIRY_SECONDS
    try:
        return abs(process_birth(psutil.Process(int(row["pid"]))) - float(row["birth"])) > 2.0
    except (psutil.NoSuchProcess, psutil.ZombieProcess):
        return True
    except (psutil.Error, OSError, KeyError, TypeError, ValueError):
        return False


def _live_reservations(paths: StoragePaths) -> list[Reservation]:
    found: list[Reservation] = []
    for path in sorted(paths.reservations.glob(f"*{_SUFFIX}")):
        try:
            row = json.loads(path.read_text(encoding="utf-8-sig"))
            reservation = Reservation(path, int(row["bytes"]), str(row["bot"]), int(row["device"]))
        except FileNotFoundError:
            continue
        except (OSError, ValueError, KeyError, TypeError):
            logger.warning("Dropping an unreadable storage reservation")
            path.unlink(missing_ok=True)
            continue
        if _owner_is_gone(row):
            path.unlink(missing_ok=True)
            continue
        found.append(reservation)
    return found


@contextlib.contextmanager
def _locked(paths: StoragePaths) -> Iterator[None]:
    from pm.filesystem import lock_path

    descriptor = lock_path(paths.ledger_lock, timeout=_LOCK_TIMEOUT_SECONDS)
    if descriptor is None:
        raise TimeoutError("storage ledger is busy")
    try:
        yield
    finally:
        os.close(descriptor)


def _shortage(policy: Policy, paths: StoragePaths, target: Path, bot: str, needed: int,
              temporary: bool) -> Shortage | None:
    from disk_storage.usage import read_usage

    device = os.stat(target).st_dev
    live = _live_reservations(paths)
    promised = sum(row.bytes for row in live if row.device == device)
    headroom = max(_CHAT_HEADROOM_BYTES, policy.floor_bytes // _CHAT_HEADROOM_SHARE) if policy.floor_bytes else 0
    if free_bytes(target) - promised - needed < policy.floor_bytes + headroom:
        return Shortage.FREE_SPACE
    if temporary:
        return None
    usage = read_usage(paths)
    if policy.budget_bytes and usage.hermes_bytes + sum(row.bytes for row in live) + needed > policy.budget_bytes:
        return Shortage.BUDGET
    limit = policy.bot_limit(bot)
    mine = usage.bot_bytes(bot) + sum(row.bytes for row in live if row.bot == bot)
    if limit and mine + needed > limit:
        return Shortage.BOT_LIMIT
    return None


def _record(paths: StoragePaths, target: Path, bot: str, purpose: str, needed: int) -> Path:
    pid, birth = _own_identity()
    row = {"pid": pid, "birth": birth, "host": socket.gethostname(), "at": time.time(), "bytes": needed,
           "bot": bot, "device": os.stat(target).st_dev, "purpose": purpose}
    path = paths.reservations / f"{uuid.uuid4().hex}{_SUFFIX}"
    staging = path.with_suffix(".new")
    try:
        staging.write_text(json.dumps(row), encoding="utf-8")
        staging.replace(path)
    except OSError:
        staging.unlink(missing_ok=True)
        raise
    return path


@contextlib.contextmanager
def reserve(purpose: str, needed: int, *, target: Path | None = None, home: Path | None = None,
            shared: bool = False, temporary: bool = False) -> Iterator[None]:
    from hermes_constants import get_default_hermes_root, get_hermes_home

    home = home or get_hermes_home()
    root = get_default_hermes_root(home=home)
    paths = StoragePaths(root)
    policy = load_policy(root)
    if needed <= 0 or not policy.mode.refuses:
        yield
        return
    target = existing(target or home)
    bot = "" if shared else bot_name_for(root, home)
    held: Path | None = None
    try:
        paths.prepare()
        with _locked(paths):
            shortage = _shortage(policy, paths, target, bot, needed, temporary)
            if shortage is None:
                held = _record(paths, target, bot, purpose, needed)
    except OSError as exc:
        logger.warning("Storage reservation for %s could not be recorded: %s", purpose, exc)
        raise StorageRefused(Shortage.UNAVAILABLE, purpose, needed) from exc
    if shortage is not None:
        logger.warning("Refused %s: %s, %d bytes requested", purpose, shortage.value, needed)
        raise StorageRefused(shortage, purpose, needed)
    try:
        yield
    finally:
        if held is not None:
            held.unlink(missing_ok=True)


def promised_bytes(paths: StoragePaths) -> int:
    with _locked(paths):
        return sum(row.bytes for row in _live_reservations(paths))
