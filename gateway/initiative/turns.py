from __future__ import annotations

import logging
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from gateway.initiative import chat

logger = logging.getLogger(__name__)

PRODUCER = "initiative"
TYPING_GRACE_SECONDS = 20.0


class Outcome(StrEnum):
    WAITING = "waiting"
    SPOKE = "spoke"
    SILENT = "silent"
    INTERRUPTED = "interrupted"
    FAILED = "failed"
    LOST = "lost"


@dataclass(frozen=True, slots=True)
class Result:
    outcome: Outcome
    text: str = ""


class NotAdmitted(Exception):
    pass


class Turns(Protocol):
    def owned(self, home: Path) -> bool: ...

    def locate(self, home: Path) -> str | None: ...

    def busy(self, home: Path, chat_id: str, now: float) -> bool: ...

    def admit(self, home: Path, chat_id: str, seed: str, text: str) -> str: ...

    def result(self, home: Path, admission_id: str) -> Result: ...


def _owner(home):
    from gateway.session_cron import owner_for_home
    bound = owner_for_home(home)
    if bound is None:
        raise NotAdmitted("no gateway in this process owns this profile")
    return bound[0]


def _store(authority):
    from gateway.session_persistence import authority_persistence
    return authority_persistence(authority)


def _recent_device_input(authority, now: float) -> bool:
    from gateway.reach_presence import slot_of
    slots = (slot_of(transport) for transport in list(authority.events.values()))
    latest = max((slot.last_input_at for slot in slots if slot is not None and slot.last_input_at), default=None)
    return latest is not None and now - latest < TYPING_GRACE_SECONDS


class BotChat:
    def owned(self, home: Path) -> bool:
        from gateway.session_cron import owner_for_home
        return owner_for_home(home) is not None

    def locate(self, home: Path) -> str | None:
        return chat.bot_chat_id(home)

    def busy(self, home: Path, chat_id: str, now: float) -> bool:
        authority = _owner(home)
        if _store(authority).admissions.list(session_id=chat_id, pending_only=True):
            return True
        return _recent_device_input(authority, now)

    def admit(self, home: Path, chat_id: str, seed: str, text: str) -> str:
        from gateway.session_automation import wake_identity
        from gateway.session_cron import deliver_to_local_chat
        error = deliver_to_local_chat(home, chat_id, text, producer=PRODUCER, identity_seed=seed)
        if error is not None:
            raise NotAdmitted(error)
        authority = _owner(home)
        live = authority.sessions.get(chat_id)
        if live is None:
            raise NotAdmitted("the chat is not live after admission")
        found = _store(authority).admissions.match(
            session_id=chat_id, request_id=wake_identity(PRODUCER, live.route, seed))
        if not found:
            raise NotAdmitted("the admission is not visible yet")
        return found[0].admission_id

    def result(self, home: Path, admission_id: str) -> Result:
        from gateway.response_filters import is_intentional_silence_response
        from gateway.session_results import admission_result
        store = _store(_owner(home))
        row = store.admissions.get(admission_id=admission_id)
        if row is None or row.status == "unknown":
            return Result(Outcome.LOST)
        if row.status != "terminal":
            return Result(Outcome.WAITING)
        saved = admission_result(store, admission_id)
        text = str(((saved or {}).get("result") or {}).get("final_response") or "").strip()
        if row.outcome == "completed":
            return Result(Outcome.SILENT if not text or is_intentional_silence_response(text) else Outcome.SPOKE, text)
        if row.outcome == "interrupted":
            return Result(Outcome.INTERRUPTED)
        return Result(Outcome.FAILED)
