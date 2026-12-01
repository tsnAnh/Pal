from __future__ import annotations

import json
import re
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path

from gateway.chat_audience import PendingPerson
from hermes_constants import get_default_hermes_root
from utils import atomic_json_write

MAX_PENDING = 20
QUIET_AFTER_DISMISS_S = 24 * 3600.0
MAX_DISMISSED = 500
MAX_NAME_CHARS = 64
_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")


def clean_name(raw: str) -> str:
    return _CONTROL.sub(" ", str(raw or "")).strip()[:MAX_NAME_CHARS]


class PendingAccess:
    """Strangers who addressed the shared Discord bot, awaiting the owner's yes or no.

    The pairing store is not used: it keeps three codes an hour, no channel and no quiet period, and a code is a
    secret the stranger would have to be sent. This list holds only who and where, never what was said.
    The gateway adapter writes it and the owner's RPC process reads and edits it, so every change is read,
    changed and written back under one file lock.
    """

    def __init__(self, path: Path | None = None, clock: Callable[[], float] = time.time):
        self.path = path or get_default_hermes_root() / "chat_discord" / "pending-access.json"
        self._clock = clock
        self._lock = threading.Lock()

    def _read(self) -> tuple[list[dict], dict[str, float]]:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return [], {}
        pending = [entry for entry in raw.get("pending", []) if isinstance(entry, dict) and entry.get("user_id")]
        dismissed = {str(k): float(v) for k, v in (raw.get("dismissed") or {}).items() if isinstance(v, (int, float))}
        return pending, dismissed

    def _write(self, pending: list[dict], dismissed: dict[str, float]) -> None:
        newest = sorted(dismissed.items(), key=lambda item: item[1], reverse=True)[:MAX_DISMISSED]
        atomic_json_write(self.path, {"pending": pending, "dismissed": dict(newest)})

    @contextmanager
    def _locked(self) -> Iterator[None]:
        from hermes_cli.auth import _file_lock
        with _file_lock(self.path.with_suffix(".lock"), _LOCK_HOLDER, 10.0, "Timed out waiting for the pending access lock"), self._lock:
            yield

    def _live_dismissals(self, dismissed: dict[str, float]) -> dict[str, float]:
        now = self._clock()
        return {user: at for user, at in dismissed.items() if now - at < QUIET_AFTER_DISMISS_S}

    def _already_known(self, user_id: str) -> bool:
        pending, dismissed = self._read()
        return any(entry["user_id"] == user_id for entry in pending) or user_id in self._live_dismissals(dismissed)

    def record(self, user_id: str, display_name: str, channel_id: str) -> bool:
        if self._already_known(user_id):
            return False
        with self._locked():
            pending, dismissed = self._read()
            dismissed = self._live_dismissals(dismissed)
            if user_id in dismissed or any(entry["user_id"] == user_id for entry in pending) or len(pending) >= MAX_PENDING:
                return False
            entry = PendingPerson(user_id, clean_name(display_name), self._clock(), str(channel_id))
            self._write([*pending, asdict(entry)], dismissed)
            return True

    def entries(self) -> list[PendingPerson]:
        pending, _ = self._read()
        return [PendingPerson(str(e["user_id"]), str(e.get("display_name", "")), float(e.get("first_seen_at", 0)),
                            str(e.get("channel_id", ""))) for e in pending]

    def remove(self, user_id: str, *, quiet: bool) -> bool:
        with self._locked():
            pending, dismissed = self._read()
            kept = [entry for entry in pending if entry["user_id"] != user_id]
            if len(kept) == len(pending):
                return False
            dismissed = self._live_dismissals(dismissed)
            if quiet:
                dismissed[user_id] = self._clock()
            self._write(kept, dismissed)
            return True


_LOCK_HOLDER = threading.local()
