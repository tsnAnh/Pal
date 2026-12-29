from __future__ import annotations

import json
import logging
import re
import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from enum import StrEnum
from pathlib import Path

from tools.connector_access.origin import Ask
from tools.skill_usage import skill_file_lock
from utils import atomic_json_write

logger = logging.getLogger(__name__)

PENDING_LIMIT = 25
BOT_CHAT = ""
_ID = re.compile(r"cr-[0-9a-f]{16}")


class Outcome(StrEnum):
    ALLOWED = "allowed"
    DENIED = "denied"


class Raised(StrEnum):
    WAITING = "waiting"
    DENIED = "denied"
    FULL = "full"


@dataclass(frozen=True, slots=True)
class Request:
    prompt_id: str
    connector: str
    name: str
    reason: str
    asked_directly: bool
    asks: tuple[Ask, ...]
    created_at: float
    hosted: bool = False
    placed_in: str | None = None
    outcome: Outcome | None = None

    @classmethod
    def parse(cls, raw: dict) -> Request:
        return cls(**{**raw, "asks": tuple(Ask.parse(ask) for ask in raw["asks"]),
                      "outcome": Outcome(raw["outcome"]) if raw["outcome"] else None})

    @property
    def lane(self) -> str:
        return self.asks[0].lane

    def joined(self, asks: tuple[Ask, ...], reason: str, asked_directly: bool) -> Request:
        known = {(ask.origin, ask.chat) for ask in self.asks}
        added = tuple(ask for ask in asks if (ask.origin, ask.chat) not in known)
        better = asked_directly and not self.asked_directly
        return replace(self, asks=(*self.asks, *added), reason=reason if better else self.reason,
                       asked_directly=self.asked_directly or asked_directly)


def owns(prompt_id: object) -> bool:
    return isinstance(prompt_id, str) and _ID.fullmatch(prompt_id) is not None


def folder(home: Path) -> Path:
    return Path(home) / "runtime" / "connector_requests"


@contextmanager
def locked(home: Path) -> Iterator[Path]:
    root = folder(home)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with skill_file_lock(root / ".lock"):
        yield root


def load(home: Path, prompt_id: str) -> Request | None:
    path = folder(home) / f"{prompt_id}.json"
    try:
        return Request.parse(json.loads(path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return None
    except (OSError, ValueError, TypeError, KeyError):
        logger.warning("Unreadable connector request %s", path.name, exc_info=True)
        return None


def every(home: Path) -> list[Request]:
    found = (load(home, path.stem) for path in folder(home).glob("cr-*.json"))
    return sorted((request for request in found if request), key=lambda request: (request.created_at, request.prompt_id))


def pending(home: Path) -> list[Request]:
    return [request for request in every(home) if request.outcome is None]


def save(home: Path, request: Request) -> None:
    atomic_json_write(folder(home) / f"{request.prompt_id}.json", asdict(request), mode=0o600)


def drop(home: Path, prompt_id: str) -> None:
    (folder(home) / f"{prompt_id}.json").unlink(missing_ok=True)


def _denied_path(home: Path) -> Path:
    return folder(home) / "denied.json"


def _denied(home: Path) -> dict[str, dict[str, list[str]]]:
    try:
        return json.loads(_denied_path(home).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def remember_denied(home: Path, request: Request, chats: tuple[str, ...]) -> None:
    denied = _denied(home)
    turns = sorted({ask.turn_id for ask in request.asks if ask.turn_id})
    denied.setdefault(request.connector, {}).update(dict.fromkeys(chats, turns))
    atomic_json_write(_denied_path(home), denied, mode=0o600)


def forget_denied(home: Path, connector: str, chats: tuple[str, ...] | None = None) -> None:
    denied = _denied(home)
    kept = {} if chats is None else {
        chat: turns for chat, turns in denied.get(connector, {}).items() if chat not in chats}
    if kept == denied.get(connector, {}):
        return
    denied.pop(connector, None)
    atomic_json_write(_denied_path(home), {**denied, **({connector: kept} if kept else {})}, mode=0o600)


def raise_for(home: Path, connector: str, name: str, reason: str, ask: Ask, *, hosted: bool, asked_directly: bool,
              owner_asked: bool) -> Raised:
    with locked(home):
        turns = _denied(home).get(connector, {})
        refused_in = tuple(chat for chat in (ask.chat, ask.lane) if chat in turns)
        if refused_in:
            if not owner_asked or any(ask.turn_id in turns[chat] for chat in refused_in):
                return Raised.DENIED
            forget_denied(home, connector, refused_in)
        waiting = pending(home)
        same = next((request for request in waiting if request.connector == connector and request.lane == ask.lane), None)
        if same is not None:
            save(home, same.joined((ask,), reason, asked_directly))
            return Raised.WAITING
        if len(waiting) >= PENDING_LIMIT:
            return Raised.FULL
        save(home, Request(f"cr-{secrets.token_hex(8)}", connector, name, reason, asked_directly, (ask,), ask.at, hosted))
        return Raised.WAITING
