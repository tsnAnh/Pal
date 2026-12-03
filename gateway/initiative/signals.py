from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True, slots=True)
class Signal:
    key: str
    source: str
    story: str
    text: str
    at: float
    urgent: bool = False
    trusted: bool = False
    link: str | None = None


@dataclass(frozen=True, slots=True)
class Collected:
    signals: tuple[Signal, ...]
    cursor: Mapping[str, object]


class Collector(Protocol):
    name: str
    interval_seconds: int

    def available(self, home: Path) -> bool: ...

    def collect(self, home: Path, cursor: Mapping[str, object] | None, now: float) -> Collected: ...

    def still_true(self, home: Path, signal: Signal) -> bool: ...
