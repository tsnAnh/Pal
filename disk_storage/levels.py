from __future__ import annotations

from enum import IntEnum

EXIT_GAP = 1.25


class Level(IntEnum):
    NORMAL = 0
    LOW = 1
    HIGH = 2
    CRITICAL = 3

    @property
    def label(self) -> str:
        return self.name.lower()


_ENTER_AT_FLOORS = ((Level.CRITICAL, 1.0), (Level.HIGH, 1.5), (Level.LOW, 2.0))


def _level_at(free_bytes: int, floor_bytes: int, gap: float) -> Level:
    for level, floors in _ENTER_AT_FLOORS:
        if free_bytes < floor_bytes * floors * gap:
            return level
    return Level.NORMAL


def next_level(previous: Level, free_bytes: int, floor_bytes: int) -> Level:
    entered = _level_at(free_bytes, floor_bytes, 1.0)
    if entered >= previous:
        return entered
    return min(previous, _level_at(free_bytes, floor_bytes, EXIT_GAP))
