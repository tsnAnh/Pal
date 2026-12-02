from __future__ import annotations

import threading
from collections.abc import Callable


class WakeableEvent(threading.Event):
    def __init__(self) -> None:
        super().__init__()
        self._wakers: set[Callable[[], None]] = set()
        self._wakers_lock = threading.Lock()

    def add_waker(self, waker: Callable[[], None]) -> None:
        with self._wakers_lock:
            self._wakers.add(waker)
        if self.is_set():
            waker()

    def remove_waker(self, waker: Callable[[], None]) -> None:
        with self._wakers_lock:
            self._wakers.discard(waker)

    def set(self) -> None:
        super().set()
        with self._wakers_lock:
            wakers = tuple(self._wakers)
        for waker in wakers:
            waker()
