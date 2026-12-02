from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass

from utils.file_events import FileEventHub, shared_hub

POLL_S = 0.5


@dataclass(frozen=True)
class PassResult:
    retry_at: dict[str, float]
    inputs: tuple[str, ...] | None = None


RunPass = Callable[[frozenset[str] | None, bool], PassResult]


class WatchLoop:
    def __init__(self, run_pass: RunPass, *, hub: FileEventHub | None = None, poll_s: float = POLL_S) -> None:
        self._run_pass = run_pass
        self._subscription = (hub or shared_hub()).subscribe()
        self._poll_s = poll_s
        self._retry_at: dict[str, float] = {}
        self._closed = False

    def poke(self) -> None:
        self._subscription.event.set()

    def close(self) -> None:
        self._closed = True
        self.poke()
        self._subscription.close()

    def run(self) -> None:
        self._pass(None, False)
        while not self._closed:
            self.step()

    def step(self) -> None:
        if self._subscription.live:
            due = self._wait_for_wake()
            if not self._closed:
                self._pass(due, True)
        else:
            time.sleep(self._poll_s)
            self._pass(None, False)

    def _wait_for_wake(self) -> frozenset[str] | None:
        timeout = max(0.0, min(self._retry_at.values()) - time.monotonic()) if self._retry_at else None
        woken = self._subscription.event.wait(timeout)
        self._subscription.event.clear()
        if woken:
            return None
        now = time.monotonic()
        return frozenset(event for event, at in self._retry_at.items() if at <= now)

    def _pass(self, due: frozenset[str] | None, event_driven: bool) -> None:
        result = self._run_pass(due, event_driven)
        kept = {} if due is None else {event: at for event, at in self._retry_at.items() if event not in due}
        self._retry_at = kept | result.retry_at
        if result.inputs is not None:
            self._subscription.watch(result.inputs)


_current: WatchLoop | None = None


def install(run_pass: RunPass) -> WatchLoop:
    global _current
    _current = WatchLoop(run_pass)
    return _current


def poke() -> None:
    if _current is not None:
        _current.poke()


class LiveState(dict):
    def _moved(self) -> None:
        poke()

    def __setitem__(self, key, value) -> None:
        super().__setitem__(key, value)
        self._moved()

    def __delitem__(self, key) -> None:
        super().__delitem__(key)
        self._moved()

    def pop(self, *args):
        present = bool(args) and args[0] in self
        value = super().pop(*args)
        if present:
            self._moved()
        return value

    def popitem(self):
        item = super().popitem()
        self._moved()
        return item

    def clear(self) -> None:
        super().clear()
        self._moved()

    def update(self, *args, **kwargs) -> None:
        super().update(*args, **kwargs)
        self._moved()

    def setdefault(self, key, default=None):
        if key not in self:
            self._moved()
        return super().setdefault(key, default)
