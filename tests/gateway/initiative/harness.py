from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime, time
from pathlib import Path

from gateway.initiative.engine import Engine
from gateway.initiative.signals import Collected, Signal
from gateway.initiative.turns import NotAdmitted, Outcome, Result

BASE = datetime.combine(date.today(), time(12)).timestamp()
MINUTE = 60.0
HOUR = 3600.0
ON = "proactive:\n  initiative: true\n  quiet_hours: null\n  min_gap_minutes: 0\n  daily_budget: 50\n"


class Clock:
    def __init__(self, now: float = BASE) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> float:
        self.now += seconds
        return self.now


def signal(key: str, *, story: str | None = None, source: str = "fake", text: str | None = None, urgent: bool = False,
           trusted: bool = True, at: float | None = None, link: str | None = None) -> Signal:
    return Signal(key=key, source=source, story=story or f"{source}:{key}", text=text or f"fact {key}",
                  at=BASE if at is None else at, urgent=urgent, trusted=trusted, link=link)


class FakeCollector:
    interval_seconds = 60

    def __init__(self, name: str = "fake") -> None:
        self.name = name
        self.queue: list[Signal] = []
        self.calls: list[Mapping | None] = []
        self.fail: Exception | None = None
        self.is_available = True
        self.alive: dict[str, bool] = {}

    def available(self, home: Path) -> bool:
        return self.is_available

    def collect(self, home: Path, cursor: Mapping | None, now: float) -> Collected:
        self.calls.append(cursor)
        if self.fail is not None:
            raise self.fail
        found, self.queue = tuple(self.queue), []
        return Collected(found, {"n": len(self.calls)})

    def still_true(self, home, signal: Signal) -> bool:
        return self.alive.get(signal.key, True)


class FakeTurns:
    def __init__(self, chat_id: str | None = "local-bot-chat") -> None:
        self.chat_id = chat_id
        self.owner = True
        self.is_busy = False
        self.refuse = False
        self.texts: dict[str, str] = {}
        self.results: dict[str, Result] = {}
        self.order: list[str] = []

    def owned(self, home: Path) -> bool:
        return self.owner

    def locate(self, home: Path) -> str | None:
        return self.chat_id

    def busy(self, home: Path, chat_id: str, now: float) -> bool:
        return self.is_busy

    def admit(self, home: Path, chat_id: str, seed: str, text: str) -> str:
        if self.refuse:
            raise NotAdmitted("the owner is draining")
        admission_id = f"admission-{seed}"
        if admission_id not in self.texts:
            self.order.append(admission_id)
        self.texts.setdefault(admission_id, text)
        return admission_id

    def result(self, home: Path, admission_id: str) -> Result:
        return self.results.get(admission_id, Result(Outcome.WAITING))

    def finish(self, result: Result, *, index: int = -1) -> None:
        self.results[self.order[index]] = result

    @property
    def turns(self) -> int:
        return len(self.order)

    @property
    def last_text(self) -> str:
        return self.texts[self.order[-1]]


class Pushes:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    def __call__(self, home: Path, round_id: str, text: str) -> str:
        self.sent.append((round_id, text))
        return f"offer-{round_id[:6]}"


def make_engine(collectors: Mapping[str, object], turns: FakeTurns, clock: Clock, pushes: Pushes | None = None,
                **kwargs) -> Engine:
    pushes = pushes if pushes is not None else Pushes()
    return Engine(lambda: dict(collectors), turns, clock=clock, push=pushes, **kwargs)


def write_config(home: Path, text: str = ON) -> None:
    (home / "config.yaml").write_text(text, encoding="utf-8")
