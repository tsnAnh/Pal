from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
from enum import StrEnum
from typing import Optional

from hermes_time import get_timezone

MAX_TEXT_CHARS = 400
MAX_TOPIC_CHARS = 60


class Scope(StrEnum):
    BOT = "bot"
    PROJECT = "project"
    GLOBAL = "global"


class Status(StrEnum):
    ACTIVE = "active"
    SUPERSEDED = "superseded"


class DecisionRefused(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class NewDecision:
    text: str
    topic: str
    source: str
    scope: Scope = Scope.BOT


@dataclass(frozen=True, slots=True)
class Decision:
    id: str
    text: str
    topic: str
    scope: Scope
    source: str
    said_at: float
    supersedes: Optional[str]
    status: Status

    def decided_on(self) -> str:
        return datetime.fromtimestamp(self.said_at, get_timezone()).strftime("%Y-%m-%d")

    def public(self) -> dict:
        return asdict(self)
