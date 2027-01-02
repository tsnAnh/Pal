from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from agent.runtime_scope import bind_state, scope_for_profile
from gateway.initiative.collectors._support import Deadline, run_cli
from gateway.initiative.collectors.github_client import Gh, GithubRefused, gh_env, gh_ready
from tui_gateway.pr_status import deliveries
from tui_gateway.pr_status.deliveries import Delivery
from tui_gateway.pr_status.github import PrRecord, read_pull
from tui_gateway.pr_status.links import Mentions, PullRef, read_mentions

logger = logging.getLogger(__name__)

TRACKED_SECONDS = 24 * 3600.0
FRESH_SECONDS = 20.0
SETTLE_SECONDS = 2.0
READ_BUDGET_SECONDS = 20.0
PARALLEL_READS = 6
JOB_STEPS_KEPT = 1000

Schedule = Callable[[float, Callable[[], None]], None]


class GithubNotConnected(Exception):
    pass


def _timer(delay: float, run: Callable[[], None]) -> None:
    timer = threading.Timer(delay, run)
    timer.daemon = True
    timer.start()


def _stamp(path: Path) -> tuple[int, int] | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    return stat.st_mtime_ns, stat.st_size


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

    def touched_by(self, events: Iterable[Delivery]) -> set[PullRef]:
        return {ref for ref in self.refs() for event in events if event.repo == ref.full_repo.lower()
                and (ref.number in event.numbers or self._head(ref) in event.shas)}

    def _head(self, ref: PullRef) -> str | None:
        record = self.records.get(ref)
        return record.head_sha if record and record.head_sha else None


class Board:
    """Reads GitHub on a list call and when a GitHub delivery this gateway received, on any bot's route, names a pull
    request a chat tracks; each chat reads only the pull requests its own bot mentioned, with that bot's login."""

    def __init__(self, connected: Callable[[Path], bool], notify: Callable[[Path, str], None],
                 clock: Callable[[], float] = time.monotonic, schedule: Schedule = _timer,
                 log_home: Callable[[], Path] = deliveries.log_home) -> None:
        self._connected = connected
        self._notify = notify
        self._clock = clock
        self._schedule = schedule
        self._log_home = log_home
        self._tracked: dict[tuple[Path, str], _Tracked] = {}
        self._jobs: dict[tuple[str, int], str | None] = {}
        self._stamps: dict[Path, tuple] = {}
        self._log_stamp: tuple[int, int] | None = None
        self._seen: int | None = None
        self._pending: set[Path] = set()
        self._settling = False
        self._lock = threading.Lock()

    def list_status(self, home: Path, session_id: str, stored_id: str) -> dict[str, Any]:
        with bind_state(scope_for_profile(home), secrets={}, terminal=False):
            if not gh_ready(home):
                raise GithubNotConnected
            now = self._clock()
            with self._lock:
                tracked = self._tracked.setdefault((home, session_id), _Tracked(home, session_id, stored_id, now))
                tracked.listed_at, tracked.stored_id = now, stored_id
                if self._seen is None:
                    self._seen, self._log_stamp = deliveries.read(self._log_home()).seq, self._log_file_stamp()
                if home not in self._stamps:
                    self._stamps[home] = self._home_stamp(home)
            with tracked.lock:
                mentions = read_mentions(home, stored_id, tracked.mentions)
                fresh = (tracked.read_at is not None and self._clock() - tracked.read_at < FRESH_SECONDS
                         and mentions.refs == tracked.refs())
                if fresh:
                    tracked.mentions = mentions
                else:
                    try:
                        self._read(tracked, mentions, mentions.refs)
                    except GithubRefused:
                        raise GithubNotConnected from None
                result = {"items": tracked.items(), "fetched_at": tracked.fetched_at,
                          "live": self._live(tracked.refs())}
        return result

    def watch(self) -> None:
        with self._lock:
            self._forget_old()
            homes = {tracked.home for tracked in self._tracked.values()}
            moved = set()
            for home in homes:
                stamp = self._home_stamp(home)
                if stamp != self._stamps.get(home):
                    self._stamps[home] = stamp
                    moved.add(home)
            log_stamp = self._log_file_stamp()
            if log_stamp != self._log_stamp:
                self._log_stamp = log_stamp
                moved |= homes
            if not moved:
                return
            self._pending |= moved
            if self._settling:
                return
            self._settling = True
        self._schedule(SETTLE_SECONDS, self._settle)

    def _settle(self) -> None:
        while True:
            log = deliveries.read(self._log_home())
            with self._lock:
                homes, self._pending = self._pending, set()
                if not homes:
                    self._settling = False
                    return
                events = log.after(log.seq if self._seen is None else self._seen)
                self._seen = log.seq
            for home in homes:
                try:
                    self._settle_home(home, events)
                except Exception as exc:  # health: allow BLE001 -- one bot's failed read must not stop the others
                    logger.warning("pull request update failed (%s)", type(exc).__name__)

    def _settle_home(self, home: Path, events: tuple[Delivery, ...]) -> None:
        with self._lock:
            sessions = [tracked for tracked in self._tracked.values() if tracked.home == home]
        if not self._connected(home):
            for tracked in sessions:
                tracked.read_at = None
            return
        with bind_state(scope_for_profile(home), secrets={}, terminal=False):
            if not gh_ready(home):
                return
            for tracked in sessions:
                with tracked.lock:
                    mentions = read_mentions(home, tracked.stored_id, tracked.mentions)
                    wanted = tracked.touched_by(events) | {ref for ref in mentions.refs if ref not in tracked.records}
                    if mentions.refs == tracked.refs() and not wanted:
                        continue
                    changed = self._read(tracked, mentions, wanted)
                if changed:
                    self._notify(home, tracked.session_id)

    def _read(self, tracked: _Tracked, mentions: Mentions, wanted: Iterable[PullRef]) -> bool:
        kept = {ref: tracked.records[ref] for ref in mentions.refs if ref in tracked.records}
        wanted = [ref for ref in mentions.refs if ref in set(wanted)]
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

    def _live(self, refs: tuple[PullRef, ...]) -> bool:
        log, now = deliveries.read(self._log_home()), time.time()
        return bool(refs) and all(log.covers(ref.full_repo, now) for ref in refs)

    def _forget_old(self) -> None:
        now = self._clock()
        for key in [key for key, tracked in self._tracked.items() if now - tracked.listed_at > TRACKED_SECONDS]:
            del self._tracked[key]

    def _log_file_stamp(self) -> tuple[int, int] | None:
        return _stamp(deliveries.path_for(self._log_home()))

    @staticmethod
    def _home_stamp(home: Path) -> tuple:
        return tuple(_stamp(path) for path in (Path(home) / "state.db", Path(home) / "state.db-wal"))


_board: Board | None = None
_board_lock = threading.Lock()


def get_board(connected: Callable[[Path], bool], notify: Callable[[Path, str], None]) -> Board:
    global _board
    with _board_lock:
        if _board is None:
            _board = Board(connected, notify)
        return _board


def current_board() -> Board | None:
    return _board
