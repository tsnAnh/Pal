from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

DB_NAME = "problem_reports.db"
RETENTION_SECONDS = 90 * 24 * 60 * 60
MAX_REPORTS = 500
MAX_TOTAL_BYTES = 256 * 1024 * 1024
MAX_SENTENCE_CHARS = 2000
MAX_BLACK_BOX_BYTES = 1024 * 1024
MAX_CHAT_BYTES = 256 * 1024
MAX_SCREENSHOT_BYTES = 4 * 1024 * 1024
MAX_WORKAROUND_CHARS = 500
CLAIM_SECONDS = 10 * 60

_announcer_lock = threading.Lock()
_announcer: threading.Thread | None = None
_announce_again = False

_SCHEMA = """
PRAGMA secure_delete=ON;
CREATE TABLE IF NOT EXISTS reports (
    number INTEGER PRIMARY KEY AUTOINCREMENT,
    key TEXT NOT NULL UNIQUE,
    received_at REAL NOT NULL,
    group_id INTEGER NOT NULL,
    joined INTEGER NOT NULL,
    state TEXT NOT NULL,
    workaround TEXT,
    bytes INTEGER NOT NULL,
    sentence TEXT NOT NULL,
    device TEXT NOT NULL,
    app_version TEXT NOT NULL,
    black_box_version INTEGER NOT NULL,
    black_box TEXT NOT NULL,
    chat TEXT,
    screenshot BLOB
);
CREATE TABLE IF NOT EXISTS groups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    problem TEXT UNIQUE,
    total INTEGER NOT NULL DEFAULT 0,
    announced INTEGER NOT NULL DEFAULT 0,
    claimed_at REAL
);
CREATE TABLE IF NOT EXISTS releases (
    group_id INTEGER NOT NULL,
    fix TEXT NOT NULL,
    platform TEXT NOT NULL,
    build TEXT NOT NULL,
    PRIMARY KEY (group_id, fix, platform)
);
"""


class State(StrEnum):
    RECEIVED = "received"
    REPRODUCED = "reproduced"
    FIXING = "fixing"
    NEW_BUILD = "new_build"


class Platform(StrEnum):
    MAC = "mac"
    IOS = "ios"


class RedactionUnavailable(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Problem:
    source: str
    method: str
    reason: str
    code: int | None


@dataclass(frozen=True, slots=True)
class Report:
    key: str
    sentence: str
    device: str
    app_version: str
    black_box_version: int
    black_box: str
    chat: str | None = None
    screenshot: bytes | None = None
    problem: Problem | None = None


@dataclass(frozen=True, slots=True)
class Stored:
    number: int
    black_box_version: int
    black_box: str
    problem: Problem | None


@dataclass(frozen=True, slots=True)
class Status:
    report: int
    state: State
    joined: int
    workaround: str | None
    received_at: float


@dataclass(frozen=True, slots=True)
class Detail:
    report: int
    state: State
    workaround: str | None
    joined: int
    device: str
    app_version: str
    problem: Problem | None
    sentence: str
    chat: str | None


def _open(root: Path | None) -> AbstractContextManager[sqlite3.Connection]:
    from hermes_cli.sqlite_util import open_db, transaction
    from hermes_constants import ensure_private_store, get_default_hermes_root

    root = Path(root or get_default_hermes_root())
    directory = root / "problem_reports"
    ensure_private_store(directory, home=root)
    path = directory / DB_NAME
    path.touch(mode=0o600)
    os.chmod(path, 0o600)
    conn = open_db(path, db_label=DB_NAME, busy_timeout_ms=5_000,
                   initialize=lambda c: c.executescript(_SCHEMA))
    return transaction(conn, immediate=True)


def _mask(text: str) -> str:
    from agent.redact import REDACTION_UNAVAILABLE, redact_for_egress

    masked = redact_for_egress(text, urls=True)
    if masked == REDACTION_UNAVAILABLE:
        raise RedactionUnavailable
    return masked


def _prune(conn: sqlite3.Connection, keep: int) -> None:
    conn.execute("DELETE FROM reports WHERE received_at < ? AND number != ?", (time.time() - RETENTION_SECONDS, keep))
    conn.execute("DELETE FROM reports WHERE number NOT IN (SELECT number FROM reports ORDER BY number DESC LIMIT ?)",
                 (MAX_REPORTS,))
    conn.execute("DELETE FROM reports WHERE number != ? AND number IN (SELECT number FROM "
                 "(SELECT number, SUM(bytes) OVER (ORDER BY number DESC) AS held FROM reports) WHERE held > ?)",
                 (keep, MAX_TOTAL_BYTES))
    conn.execute("DELETE FROM groups WHERE id NOT IN (SELECT group_id FROM reports)")
    conn.execute("DELETE FROM releases WHERE group_id NOT IN (SELECT id FROM groups)")


def submit(report: Report, *, root: Path | None = None) -> int:
    sentence, device, app_version = _mask(report.sentence), _mask(report.device), _mask(report.app_version)
    black_box = _mask(report.black_box)
    chat = None if report.chat is None else _mask(report.chat)
    problem = None
    if (p := report.problem) is not None:
        problem = json.dumps([_mask(p.source), _mask(p.method), _mask(p.reason), p.code])
    texts = (sentence, device, app_version, black_box, chat or "")
    size = sum(len(text.encode()) for text in texts) + len(report.screenshot or b"")
    with _open(root) as conn:
        if stored := conn.execute("SELECT number FROM reports WHERE key = ?", (report.key,)).fetchone():
            return stored["number"]
        group = conn.execute("SELECT id, total FROM groups WHERE problem = ?", (problem,)).fetchone()
        group_id, joined = (group["id"], group["total"]) if group else (
            conn.execute("INSERT INTO groups (problem) VALUES (?)", (problem,)).lastrowid, 0)
        previous = conn.execute("SELECT state, workaround FROM reports WHERE group_id = ? ORDER BY number DESC LIMIT 1",
                                (group_id,)).fetchone()
        same_build = conn.execute("SELECT state FROM reports WHERE group_id = ? AND app_version = ? "
                                  "ORDER BY number DESC LIMIT 1", (group_id, app_version)).fetchone()
        state, workaround = (previous["state"], previous["workaround"]) if previous else (State.RECEIVED, None)
        # "new build" is the fix only for a build already reported broken; an unseen one may be the fixed build.
        if same_build:
            state = same_build["state"]
        elif state == State.NEW_BUILD:
            state = State.RECEIVED
        number = conn.execute(
            "INSERT INTO reports (key, received_at, group_id, joined, state, workaround, bytes, sentence, device, "
            "app_version, black_box_version, black_box, chat, screenshot) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (report.key, time.time(), group_id, joined, state, workaround, size, sentence, device, app_version,
             report.black_box_version, black_box, chat, report.screenshot)).lastrowid
        conn.execute("UPDATE groups SET total = total + 1 WHERE id = ?", (group_id,))
        _prune(conn, number)
        return number


def status(number: int, *, root: Path | None = None) -> Status | None:
    with _open(root) as conn:
        _prune(conn, 0)
        row = conn.execute("SELECT state, joined, workaround, received_at FROM reports WHERE number = ?",
                           (number,)).fetchone()
    if row is None:
        return None
    return Status(number, State(row["state"]), row["joined"], row["workaround"], row["received_at"])


def fetch(number: int, *, root: Path | None = None) -> Stored | None:
    with _open(root) as conn:
        row = conn.execute("SELECT r.black_box_version, r.black_box, g.problem FROM reports r "
                           "JOIN groups g ON g.id = r.group_id WHERE r.number = ?", (number,)).fetchone()
    if row is None:
        return None
    problem = None if row["problem"] is None else Problem(*json.loads(row["problem"]))
    return Stored(number, row["black_box_version"], row["black_box"], problem)


def detail(number: int, *, root: Path | None = None) -> Detail | None:
    with _open(root) as conn:
        _prune(conn, 0)
        row = conn.execute("SELECT r.state, r.workaround, r.device, r.app_version, r.sentence, r.chat, g.problem, "
                           "g.total FROM reports r JOIN groups g ON g.id = r.group_id WHERE r.number = ?",
                           (number,)).fetchone()
    if row is None:
        return None
    problem = None if row["problem"] is None else Problem(*json.loads(row["problem"]))
    return Detail(number, State(row["state"]), row["workaround"], row["total"] - 1, row["device"],
                  row["app_version"], problem, row["sentence"], row["chat"])


def set_status(number: int, state: State | None = None, workaround: str | None = None, *,
               root: Path | None = None) -> bool:
    """Set the step and workaround on every report of *number*'s problem; ``None`` keeps what is there."""
    masked = None if workaround is None else _mask(workaround)[:MAX_WORKAROUND_CHARS]
    with _open(root) as conn:
        return conn.execute("UPDATE reports SET state = COALESCE(?, state), workaround = COALESCE(?, workaround) "
                            "WHERE group_id = (SELECT group_id FROM reports WHERE number = ?)",
                            (None if state is None else State(state), masked, number)).rowcount > 0


@dataclass(frozen=True, slots=True)
class Released:
    state: State
    waiting: frozenset[Platform]


def _platforms(black_box: str) -> frozenset[Platform]:
    try:
        named = str(json.loads(black_box)["platform"]).lower()
    except (ValueError, KeyError, TypeError):
        return frozenset(Platform)
    if "mac" in named:
        return frozenset({Platform.MAC})
    return frozenset({Platform.IOS}) if named in {"ios", "ipados", "iphone", "ipad"} else frozenset(Platform)


def release(number: int, fix: str, builds: Mapping[Platform, str], *, root: Path | None = None) -> Released | None:
    """Record the builds that contain *fix*; the group becomes new build once every platform it was reported from has one.

    A report whose platform cannot be read waits for both: an installable build on the wrong machine is no fix.
    """
    with _open(root) as conn:
        row = conn.execute("SELECT group_id, state FROM reports WHERE number = ?", (number,)).fetchone()
        if row is None:
            return None
        group = row["group_id"]
        conn.executemany("INSERT OR REPLACE INTO releases (group_id, fix, platform, build) VALUES (?, ?, ?, ?)",
                         [(group, fix, Platform(p), build) for p, build in builds.items()])
        built = {Platform(r["platform"]) for r in
                 conn.execute("SELECT platform FROM releases WHERE group_id = ? AND fix = ?", (group, fix))}
        needed = frozenset().union(*(_platforms(r["black_box"]) for r in
                                     conn.execute("SELECT black_box FROM reports WHERE group_id = ?", (group,))))
        state = State(row["state"])
        waiting = needed - built
        if state is State.FIXING and not waiting:
            conn.execute("UPDATE reports SET state = ? WHERE group_id = ?", (State.NEW_BUILD, group))
            state = State.NEW_BUILD
        return Released(state, waiting)


def _claim_next(after: int, root: Path | None) -> tuple[int, int] | None:
    with _open(root) as conn:
        now = time.time()
        group = conn.execute("SELECT id FROM groups WHERE announced = 0 AND id > ? "
                             "AND (claimed_at IS NULL OR claimed_at <= ?) ORDER BY id LIMIT 1",
                             (after, now - CLAIM_SECONDS)).fetchone()
        if group is None:
            return None
        conn.execute("UPDATE groups SET claimed_at = ? WHERE id = ?", (now, group["id"]))
        number = conn.execute("SELECT MIN(number) FROM reports WHERE group_id = ?", (group["id"],)).fetchone()[0]
    return group["id"], number


def announce(deliver: Callable[[int], bool], *, root: Path | None = None) -> None:
    group_id = 0
    while claimed := _claim_next(group_id, root):
        group_id, number = claimed
        accepted = False
        try:
            accepted = deliver(number)
        finally:
            with _open(root) as conn:
                conn.execute("UPDATE groups SET announced = ?, claimed_at = NULL WHERE id = ?", (accepted, group_id))


def announce_soon(run: Callable[[], None]) -> None:
    global _announcer, _announce_again
    with _announcer_lock:
        _announce_again = True
        if _announcer is None or not _announcer.is_alive():
            _announcer = threading.Thread(target=_drain, args=(run,), name="problem-announce", daemon=True)
            _announcer.start()


def _drain(run: Callable[[], None]) -> None:
    global _announcer, _announce_again
    while True:
        with _announcer_lock:
            if not _announce_again:
                _announcer = None
                return
            _announce_again = False
        run()
