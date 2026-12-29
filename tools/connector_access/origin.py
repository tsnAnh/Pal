from __future__ import annotations

import re
import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from enum import StrEnum

from agent.turn_author import is_owner_turn, owner_words
from approval.context import get_current_turn_id
from gateway.session_context import bound_session_env, bound_session_key

LOCAL_PLATFORMS = frozenset({"local", "cli", "tui", "desktop", "gui", "ios", "acp"})
REASON_LIMIT = 240
_SENTENCE_END = re.compile(r"(?<=[.!?。])\s")
_round_text: ContextVar[str] = ContextVar("connector_access_round_text", default="")


class Origin(StrEnum):
    CHAT = "chat"
    CRON = "cron"
    BOT = "bot"
    MESSAGING = "messaging"


@dataclass(frozen=True, slots=True)
class Ask:
    origin: Origin
    chat: str
    label: str
    turn_id: str
    at: float

    @classmethod
    def parse(cls, raw: dict) -> Ask:
        return cls(**{**raw, "origin": Origin(raw["origin"])})

    @property
    def lane(self) -> str:
        return self.chat if self.origin is Origin.CHAT else ""


@contextmanager
def round_text(text: str) -> Iterator[None]:
    token = _round_text.set(text)
    try:
        yield
    finally:
        _round_text.reset(token)


def one_sentence(text: str) -> str:
    first = _SENTENCE_END.split(" ".join(text.split()), maxsplit=1)[0]
    return first if len(first) <= REASON_LIMIT else f"{first[:REASON_LIMIT - 1].rstrip()}…"


def said_beside_call() -> str:
    return one_sentence(_round_text.get())


def current_ask() -> Ask:
    from cron.execution_identity import enclosing_cron_execution  # health: allow PLC0415 -- the cron package reads the home at import
    from gateway.session_ingress import admission_author  # health: allow PLC0415 -- session_ingress loads the gateway

    turn_id, now, key = get_current_turn_id() or "", time.time(), bound_session_key()
    if (run := enclosing_cron_execution()) is not None:
        return Ask(Origin.CRON, f"cron:{run.job_id}", run.job_name, turn_id, now)
    author = admission_author.get() or {}
    if author.get("is_bot"):
        return Ask(Origin.BOT, key, str(author.get("name") or author.get("id") or ""), turn_id, now)
    platform = bound_session_env("HERMES_SESSION_PLATFORM")
    if platform and platform not in LOCAL_PLATFORMS:
        return Ask(Origin.MESSAGING, key, platform.capitalize(), turn_id, now)
    return Ask(Origin.CHAT, key, "", turn_id, now)


def owner_asked_for(slug: str, name: str) -> bool:
    from tools.owner_decisions.capture import on_owner_surface  # health: allow PLC0415 -- capture loads the gateway audience stack

    words = (owner_words() or "").casefold()
    if not words or not is_owner_turn() or not on_owner_surface():
        return False
    return any(re.search(rf"(?<!\w){re.escape(term.casefold())}(?!\w)", words) for term in (slug, name) if term)
