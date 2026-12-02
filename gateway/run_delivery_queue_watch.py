"""Wake the restart-safe cron delivery drain when a worker writes the queue (#117307).

A restart-safe worker runs its job outside the gateway, queues the final send in
``cron/deliveries.db`` and polls that row once a second; the gateway drained the
queue only on its housekeeping tick, so a turn that ended in 8 s reached the user
a minute later. Between ticks the housekeeping thread now stats the queue file
(and its WAL) and drains as soon as either changed. The tick's own drain stays
as the fallback for anything the stat cannot see.

While the file-event hub is live the thread blocks until the hub reports a write
under a served profile's ``cron/`` directory (or the stop event fires) and stats
only then, so an idle gateway does no per-second work; without the hub, or with a
stop event that cannot wake it, the 1 s stat poll stays.
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Callable, Iterable, Optional

from utils.file_events import FileEventHub, shared_hub

# How often the housekeeping thread looks at the queue file between its ticks.
DELIVERY_QUEUE_WATCH_SECONDS = 1.0
DRAIN_LABEL = "Cron durable delivery queue drain"


class DeliveryQueueWatch:
    """Stamp-compare every served profile's queue file; ``drain`` when a stamp moved.

    The watch never resets itself after draining: the drain's own status writes
    move the stamp once more and cost one empty pass, after which the stamp is
    stable, while a worker that enqueued during the drain still moves it again.
    """

    def __init__(
        self, homes: Callable[[], Iterable[Optional[Path]]], drain: Callable[[], None], *,
        hub: Optional[FileEventHub] = None,
    ) -> None:
        self._homes = homes
        self.drain = drain
        self._subscription = (hub or shared_hub()).subscribe()
        self._files = self._queue_files(homes())
        self._seen = self._stamp()

    def refresh_homes(self) -> None:
        """Re-resolve the served profiles once per tick (a directory read under multiplex),
        not on every poll; a profile that appears mid-interval is drained by the tick itself. The queue
        paths are resolved here too: a poll is then one stat per file, not a path canonicalization per home."""
        self._files = self._queue_files(self._homes())
        self._subscription.watch(self._files)

    def close(self) -> None:
        self._subscription.close()

    def wait(self, stop_event, poll_s: float, idle_s: float) -> bool:
        return self._subscription.wait(stop_event, poll_s, idle_s)

    @staticmethod
    def _queue_files(homes: Iterable[Optional[Path]]) -> tuple[str, ...]:
        from cron.delivery_queue import queue_path

        files = []
        for home in homes:
            path = queue_path(home)
            files += [str(path), str(path.with_name(path.name + "-wal"))]
        return tuple(files)

    def _stamp(self) -> tuple:
        stamps = []
        for candidate in self._files:
            try:
                info = os.stat(candidate)
            except OSError:
                continue
            stamps.append((candidate, info.st_mtime_ns, info.st_size))
        return tuple(stamps)

    def changed(self) -> bool:
        current = self._stamp()
        if current == self._seen:
            return False
        self._seen = current
        return True


def wait_for_next_tick(stop_event, interval: float, watch: Optional[DeliveryQueueWatch], chore) -> None:
    """Sleep one housekeeping interval, draining the worker queue the moment it changes."""
    if watch is None:
        stop_event.wait(timeout=interval)
        return
    watch.refresh_homes()
    deadline = time.monotonic() + interval
    while True:
        remaining = max(0.0, deadline - time.monotonic())
        if watch.wait(stop_event, min(remaining, DELIVERY_QUEUE_WATCH_SECONDS), remaining):
            return
        if watch.changed():
            chore(DRAIN_LABEL, watch.drain)
        if time.monotonic() >= deadline:
            return
