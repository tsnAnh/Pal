from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from agent.runtime_scope import bind_state, scope_for_profile
from gateway.initiative.collectors._support import Deadline, run_cli
from gateway.initiative.collectors.github_client import Gh, GithubRefused, gh_env, gh_ready
from tui_gateway.pr_status.github import PrRecord, read_pull
from tui_gateway.pr_status.links import Mentions, PullRef, read_mentions

logger = logging.getLogger(__name__)

TRACKED_SECONDS = 24 * 3600.0
FRESH_SECONDS = 20.0
BUSY_SECONDS = 20.0
IDLE_SECONDS = 120.0
READ_BUDGET_SECONDS = 20.0
PARALLEL_READS = 6
JOB_STEPS_KEPT = 1000


class GithubNotConnected(Exception):
    pass


@dataclass
class _Tracked:
    home: Path
    session_id: str
    stored_id: str
    listed_at: float
    lock: threading.Lock = field(default_factory=threading.Lock)
    mentions: Mentions | None = None
    records: dict[PullRef, PrRecord] = field(default_factory=dict)
    read_at: float | None = None
    fetched_at: str | None = None
    answer: str | None = None

    def refs(self) -> tuple[PullRef, ...]:
        return self.mentions.refs if self.mentions else ()

    def items(self) -> list[dict[str, Any]]:
        return [self.records.get(ref, PrRecord(ref)).wire() for ref in self.refs()]


class Board:
    def __init__(self, connected: Callable[[Path], bool], notify: Callable[[Path, str], None],
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._connected = connected
        self._notify = notify
        self._clock = clock
        self._tracked: dict[tuple[Path, str], _Tracked] = {}
        self._jobs: dict[tuple[str, int], str | None] = {}
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        with self._lock:
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="pr-status", daemon=True)
                self._thread.start()

    def list_status(self, home: Path, session_id: str, stored_id: str) -> dict[str, Any]:
        with bind_state(scope_for_profile(home), secrets={}, terminal=False):
            if not gh_ready(home):
                raise GithubNotConnected
            now = self._clock()
            with self._lock:
                tracked = self._tracked.setdefault((home, session_id), _Tracked(home, session_id, stored_id, now))
                tracked.listed_at, tracked.stored_id = now, stored_id
            with tracked.lock:
                mentions = read_mentions(home, stored_id, tracked.mentions)
                fresh = (tracked.read_at is not None and self._clock() - tracked.read_at < FRESH_SECONDS
                         and mentions.refs == tracked.refs())
                if fresh:
                    tracked.mentions, changed = mentions, False
                else:
                    try:
                        changed = self._read(tracked, mentions, skip_settled=False)
                    except GithubRefused:
                        raise GithubNotConnected from None
                result = {"items": tracked.items(), "fetched_at": tracked.fetched_at,
                          "live": self._connected(home)}
        if changed:
            self._notify(home, session_id)
        return result

    def refresh(self) -> None:
        now = self._clock()
        with self._lock:
            for key in [key for key, tracked in self._tracked.items() if now - tracked.listed_at > TRACKED_SECONDS]:
                del self._tracked[key]
            due = list(self._tracked.values())
            busy = any(record.running for tracked in due for record in tracked.records.values())
        interval = BUSY_SECONDS if busy else IDLE_SECONDS
        for tracked in due:
            try:
                if self._refresh_one(tracked, interval):
                    self._notify(tracked.home, tracked.session_id)
            except Exception as exc:  # health: allow BLE001 -- one bot's failed refresh must not stop the others
                logger.warning("pull request refresh failed (%s)", type(exc).__name__)

    def _refresh_one(self, tracked: _Tracked, interval: float) -> bool:
        if not self._connected(tracked.home):
            return False
        with bind_state(scope_for_profile(tracked.home), secrets={}, terminal=False), tracked.lock:
            if not gh_ready(tracked.home):
                return False
            mentions = read_mentions(tracked.home, tracked.stored_id, tracked.mentions)
            if (mentions.refs == tracked.refs() and tracked.read_at is not None
                    and self._clock() - tracked.read_at < interval):
                tracked.mentions = mentions
                return False
            try:
                return self._read(tracked, mentions, skip_settled=True)
            except GithubRefused:
                tracked.mentions, tracked.read_at = mentions, self._clock()
                raise

    def _read(self, tracked: _Tracked, mentions: Mentions, *, skip_settled: bool) -> bool:
        kept = {ref: tracked.records[ref] for ref in mentions.refs if ref in tracked.records}
        wanted = [ref for ref in mentions.refs if not (skip_settled and ref in kept and kept[ref].settled)]
        answered = False
        if wanted:
            gh = Gh(gh_env(tracked.home), Deadline(READ_BUDGET_SECONDS), run_cli)
            with ThreadPoolExecutor(max_workers=PARALLEL_READS, thread_name_prefix="pr-read") as pool:
                for record, read in pool.map(lambda ref: read_pull(gh, ref, kept.get(ref), self._jobs), wanted):
                    kept[record.ref] = record
                    answered = answered or read
        if len(self._jobs) > JOB_STEPS_KEPT:
            self._jobs.clear()
        tracked.mentions, tracked.records, tracked.read_at = mentions, kept, self._clock()
        if answered:
            tracked.fetched_at = datetime.now(UTC).isoformat()
        answer = json.dumps(tracked.items(), sort_keys=True)
        changed = tracked.answer is not None and answer != tracked.answer
        tracked.answer = answer
        return changed

    def _run(self) -> None:
        while True:
            time.sleep(BUSY_SECONDS)
            self.refresh()


_board: Board | None = None
_board_lock = threading.Lock()


def get_board(connected: Callable[[Path], bool], notify: Callable[[Path, str], None]) -> Board:
    global _board
    with _board_lock:
        if _board is None:
            _board = Board(connected, notify)
        return _board
