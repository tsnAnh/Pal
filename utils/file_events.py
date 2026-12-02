from __future__ import annotations

import logging
import os
import threading
from collections.abc import Callable, Iterable

from utils.wakeable_event import WakeableEvent

logger = logging.getLogger(__name__)

STEP_MS = 100
DEBOUNCE_MS = 200
RESYNC_S = 30.0
RETRY_S = 30.0
RETRY_VANISHED_S = 0.2
MODIFIED = 2


def _nearest_directory(path: str) -> str | None:
    probe = os.path.dirname(path)
    while probe:
        if os.path.isdir(probe):
            return probe
        parent = os.path.dirname(probe)
        if parent == probe:
            return None
        probe = parent
    return None


class Subscription:
    def __init__(self, hub: FileEventHub, on_wake: Callable[[], None] | None) -> None:
        self.event = threading.Event()
        self._hub = hub
        self._on_wake = on_wake
        self._dirs: frozenset[str] = frozenset()
        self._paths: tuple[str, ...] | None = None
        self._stale = True

    @property
    def live(self) -> bool:
        return self._hub.healthy and bool(self._dirs)

    def watch(self, paths: Iterable[str]) -> None:
        self._hub.set_paths(self, paths)

    def close(self) -> None:
        self._hub.unsubscribe(self)

    def wake(self) -> None:
        self.event.set()
        if self._on_wake is not None:
            self._on_wake()

    def wait(self, stop: threading.Event, poll_s: float, idle_s: float) -> bool:
        """Block until ``stop`` is set (returns True) or there may be something to look at (returns False).

        While the hub is live and ``stop`` can wake this subscription, that is a write in a watched
        directory, the hub's resync, or ``idle_s``; otherwise the caller keeps its own ``poll_s`` timer."""
        if not (self.live and isinstance(stop, WakeableEvent)):
            return stop.wait(poll_s)
        stop.add_waker(self.wake)
        self.event.wait(idle_s)
        self.event.clear()
        return stop.is_set()


class FileEventHub:
    def __init__(self, *, step_ms: int = STEP_MS, debounce_ms: int = DEBOUNCE_MS,
                 resync_s: float = RESYNC_S, retry_s: float = RETRY_S) -> None:
        self._step_ms = step_ms
        self._debounce_ms = debounce_ms
        self._resync_s = resync_s
        self._retry_s = retry_s
        self._lock = threading.Lock()
        self._subs: list[Subscription] = []
        self._canonical: dict[str, str] = {}
        self._thread: threading.Thread | None = None
        self._restart = threading.Event()
        self._closed = False
        self._healthy = False

    @property
    def healthy(self) -> bool:
        return self._healthy

    def subscribe(self, on_wake: Callable[[], None] | None = None) -> Subscription:
        sub = Subscription(self, on_wake)
        with self._lock:
            self._subs.append(sub)
        return sub

    def unsubscribe(self, sub: Subscription) -> None:
        with self._lock:
            if sub in self._subs:
                self._subs.remove(sub)
        sub._dirs = frozenset()
        self._restart.set()

    def set_paths(self, sub: Subscription, paths: Iterable[str]) -> None:
        paths = tuple(paths)
        if paths == sub._paths and not sub._stale:
            return
        sub._stale = False
        wanted = self._directories_of(paths)
        with self._lock:
            if self._closed or sub not in self._subs:
                return
            changed = wanted != sub._dirs
            sub._dirs = wanted
            sub._paths = paths
            self._ensure_thread()
        if changed:
            self._restart.set()

    def close(self) -> None:
        self._closed = True
        self._restart.set()

    def _directories_of(self, paths: Iterable[str]) -> frozenset[str]:
        found: set[str] = set()
        for path in paths:
            if os.path.isdir(path):
                found.add(path)
            if parent := _nearest_directory(path):
                found.add(parent)
        return frozenset(self._canonical_of(directory) for directory in found)

    def _canonical_of(self, directory: str) -> str:
        known = self._canonical.get(directory)
        if known is None:
            known = self._canonical[directory] = os.path.realpath(directory)
        return known

    def _ensure_thread(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="file-events-hub", daemon=True)
            self._thread.start()

    def _union(self) -> frozenset[str]:
        with self._lock:
            wanted = frozenset().union(*(sub._dirs for sub in self._subs))
        return frozenset(directory for directory in wanted if os.path.isdir(directory))

    def _snapshot(self) -> list[Subscription]:
        with self._lock:
            return list(self._subs)

    def _wake_all(self) -> None:
        for sub in self._snapshot():
            sub.wake()

    def _set_healthy(self, healthy: bool) -> None:
        if healthy != self._healthy:
            self._healthy = healthy
            self._wake_all()

    def _run(self) -> None:
        try:
            from watchfiles._rust_notify import RustNotify
        except ImportError:
            logger.info("watchfiles is not installed; pollers keep their own timers")
            return
        failed = False
        while not self._closed:
            self._restart.clear()
            directories = self._union()
            if not directories:
                self._set_healthy(True)
                self._restart.wait()
                continue
            try:
                self._deliver(RustNotify, directories)
                failed = False
            except FileNotFoundError:
                self._restart.wait(RETRY_VANISHED_S)
            except Exception as exc:  # health: allow BLE001 -- the OS watcher is an optimisation; every consumer polls on its own timer when it fails
                if not failed:
                    logger.warning("file event watcher stopped (%s); pollers fall back to their own timers", type(exc).__name__)
                failed = True
                self._set_healthy(False)
                self._restart.wait(self._retry_s)

    def _deliver(self, notify_class, directories: frozenset[str]) -> None:
        notify = notify_class(sorted(directories), False, False, 0, False, True)
        try:
            self._set_healthy(True)
            self._wake_all()
            while True:
                result = notify.watch(self._debounce_ms, self._step_ms, int(self._resync_s * 1000), self._restart)
                if result == "timeout":
                    woken = self._snapshot()
                elif isinstance(result, str):
                    return
                else:
                    touched = {os.path.dirname(path) for _change, path in result}
                    shaped = {os.path.dirname(path) for change, path in result if change != MODIFIED}
                    with self._lock:
                        woken = [sub for sub in self._subs if not sub._dirs.isdisjoint(touched)]
                        for sub in woken:
                            sub._stale = sub._stale or not sub._dirs.isdisjoint(shaped)
                for sub in woken:
                    sub.wake()
                if self._closed or self._restart.is_set():
                    return
        finally:
            notify.close()


_shared: FileEventHub | None = None
_shared_lock = threading.Lock()


def shared_hub() -> FileEventHub:
    global _shared
    with _shared_lock:
        if _shared is None:
            _shared = FileEventHub()
        return _shared
