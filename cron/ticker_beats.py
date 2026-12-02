from __future__ import annotations

import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass

HEARTBEAT_REFRESH_SECONDS = 90.0


@dataclass(frozen=True, slots=True)
class _Beat:
    at: float
    ok: bool
    error: str | None


class TickerBeats:
    """What the multiplex ticker last wrote into each home's status markers.

    A beat is due when the home's outcome changed or the last write is older than the refresh window.
    The window sits under ``hermes cron status``'s staleness bound (``TICKER_INTERVAL_SECONDS * 3 + 20``)
    even across one skipped cycle, so a coalesced heartbeat still reads as a live ticker.
    """

    def __init__(self, refresh_s: float = HEARTBEAT_REFRESH_SECONDS,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._refresh_s = refresh_s
        self._clock = clock
        self._last: dict[str, _Beat] = {}

    def due(self, home, ok: bool, error: str | None) -> bool:
        last = self._last.get(str(home))
        return last is None or (last.ok, last.error) != (ok, error) or self._clock() - last.at >= self._refresh_s

    def may_hold_error_marker(self, home) -> bool:
        last = self._last.get(str(home))
        return last is None or last.error is not None

    def stamp(self, home, ok: bool, error: str | None) -> None:
        self._last[str(home)] = _Beat(self._clock(), ok, error)

    def retain(self, homes: Iterable) -> None:
        keep = {str(home) for home in homes}
        self._last = {home: beat for home, beat in self._last.items() if home in keep}
