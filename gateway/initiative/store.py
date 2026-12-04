from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from gateway.initiative.signals import Signal

RETENTION_SECONDS = 90 * 24 * 60 * 60
MAINTENANCE_SECONDS = 6 * 60 * 60

_SCHEMA = """
CREATE TABLE IF NOT EXISTS initiative_collectors (
    name TEXT PRIMARY KEY,
    cursor_json TEXT NOT NULL,
    collected_at REAL NOT NULL,
    failures INTEGER NOT NULL DEFAULT 0,
    retry_at REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS initiative_signals (
    key TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    story TEXT NOT NULL,
    text TEXT NOT NULL,
    at REAL NOT NULL,
    urgent INTEGER NOT NULL,
    trusted INTEGER NOT NULL,
    link TEXT,
    state TEXT NOT NULL CHECK (state IN ('pending', 'claimed', 'told', 'silent', 'dropped')),
    round_id TEXT,
    received_at REAL NOT NULL,
    settled_at REAL
);
CREATE INDEX IF NOT EXISTS idx_initiative_signals_pending ON initiative_signals (received_at) WHERE state = 'pending';
CREATE TABLE IF NOT EXISTS initiative_rounds (
    round_id TEXT PRIMARY KEY,
    state TEXT NOT NULL CHECK (state IN ('claimed', 'admitted', 'told', 'silent', 'failed')),
    attempt INTEGER NOT NULL,
    notice TEXT NOT NULL,
    chat_id TEXT NOT NULL,
    admission_id TEXT,
    created_at REAL NOT NULL,
    admitted_at REAL,
    finished_at REAL,
    offer_id TEXT,
    summary TEXT
);
CREATE TABLE IF NOT EXISTS initiative_stories (
    story TEXT PRIMARY KEY,
    told_at REAL NOT NULL,
    summary TEXT NOT NULL,
    times INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS initiative_meta (
    name TEXT PRIMARY KEY,
    value REAL NOT NULL
);
"""


class RoundState(StrEnum):
    CLAIMED = "claimed"
    ADMITTED = "admitted"
    TOLD = "told"
    SILENT = "silent"
    FAILED = "failed"


IN_FLIGHT = (RoundState.CLAIMED.value, RoundState.ADMITTED.value)


@dataclass(frozen=True, slots=True)
class CollectorState:
    name: str
    cursor: Mapping[str, object] | None
    collected_at: float
    failures: int
    retry_at: float


@dataclass(frozen=True, slots=True)
class Pending:
    signal: Signal
    received_at: float


@dataclass(frozen=True, slots=True)
class Round:
    round_id: str
    state: RoundState
    attempt: int
    notice: str
    chat_id: str
    admission_id: str | None
    created_at: float
    admitted_at: float | None
    finished_at: float | None
    offer_id: str | None
    summary: str | None

    @property
    def seed(self) -> str:
        return self.round_id if self.attempt == 1 else f"{self.round_id}:{self.attempt}"


@dataclass(frozen=True, slots=True)
class Story:
    story: str
    told_at: float
    summary: str
    times: int


def _initialize(conn: sqlite3.Connection) -> None:
    conn.executescript(_SCHEMA)


def _pending(row: sqlite3.Row) -> Pending:
    signal = Signal(key=row["key"], source=row["source"], story=row["story"], text=row["text"], at=row["at"],
                    urgent=bool(row["urgent"]), trusted=bool(row["trusted"]), link=row["link"])
    return Pending(signal, row["received_at"])


def _round(row: sqlite3.Row) -> Round:
    return Round(round_id=row["round_id"], state=RoundState(row["state"]), attempt=row["attempt"],
                 notice=row["notice"], chat_id=row["chat_id"], admission_id=row["admission_id"],
                 created_at=row["created_at"], admitted_at=row["admitted_at"], finished_at=row["finished_at"],
                 offer_id=row["offer_id"], summary=row["summary"])


def _marks(count: int) -> str:
    return ",".join("?" * count)


class Store:
    def __init__(self, home: Path | str) -> None:
        self._path = Path(home).resolve() / "state.db"

    def _open(self) -> sqlite3.Connection:
        from hermes_cli.sqlite_util import open_db
        return open_db(self._path, db_label="state.db (initiative)", busy_timeout_ms=10_000, initialize=_initialize)

    def _write(self):
        from hermes_cli.sqlite_util import transaction
        return transaction(self._open(), immediate=True)

    def _read(self, sql: str, args: Sequence = ()) -> list[sqlite3.Row]:
        conn = self._open()
        try:
            return conn.execute(sql, tuple(args)).fetchall()
        finally:
            conn.close()

    def collector(self, name: str) -> CollectorState | None:
        rows = self._read("SELECT * FROM initiative_collectors WHERE name = ?", (name,))
        if not rows:
            return None
        row = rows[0]
        return CollectorState(name, json.loads(row["cursor_json"]), row["collected_at"], row["failures"],
                              row["retry_at"])

    def save_collection(self, name: str, cursor: Mapping[str, object], signals: Iterable[Signal], now: float) -> int:
        encoded = json.dumps(dict(cursor), separators=(",", ":"), sort_keys=True)
        fresh = 0
        with self._write() as conn:
            conn.execute(
                "INSERT INTO initiative_collectors (name, cursor_json, collected_at, failures, retry_at) "
                "VALUES (?, ?, ?, 0, 0) ON CONFLICT(name) DO UPDATE SET cursor_json = excluded.cursor_json, "
                "collected_at = excluded.collected_at, failures = 0, retry_at = 0", (name, encoded, now))
            for s in signals:
                fresh += conn.execute(
                    "INSERT OR IGNORE INTO initiative_signals (key, source, story, text, at, urgent, trusted, link, "
                    "state, received_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)",
                    (s.key, s.source, s.story, s.text, s.at, int(s.urgent), int(s.trusted), s.link, now)).rowcount
        return fresh

    def note_failure(self, name: str, now: float, backoff_for) -> int:
        with self._write() as conn:
            row = conn.execute("SELECT failures FROM initiative_collectors WHERE name = ?", (name,)).fetchone()
            failures = (row["failures"] if row else 0) + 1
            conn.execute(
                "INSERT INTO initiative_collectors (name, cursor_json, collected_at, failures, retry_at) "
                "VALUES (?, 'null', ?, ?, ?) ON CONFLICT(name) DO UPDATE SET failures = excluded.failures, "
                "retry_at = excluded.retry_at",
                (name, now, failures, now + backoff_for(failures)))
        return failures

    def pending(self) -> list[Pending]:
        return [_pending(r) for r in self._read(
            "SELECT * FROM initiative_signals WHERE state = 'pending' ORDER BY received_at, key")]

    def drop(self, keys: Sequence[str], now: float) -> None:
        if not keys:
            return
        with self._write() as conn:
            conn.execute(f"UPDATE initiative_signals SET state = 'dropped', settled_at = ? "
                         f"WHERE state = 'pending' AND key IN ({_marks(len(keys))})", (now, *keys))

    def trim_pending(self, keep: int, now: float) -> int:
        with self._write() as conn:
            stale = [r["key"] for r in conn.execute(
                "SELECT key FROM initiative_signals WHERE state = 'pending' AND urgent = 0 "
                "ORDER BY received_at DESC, key LIMIT -1 OFFSET ?", (keep,))]
            if stale:
                conn.execute(f"UPDATE initiative_signals SET state = 'dropped', settled_at = ? "
                             f"WHERE key IN ({_marks(len(stale))})", (now, *stale))
        return len(stale)

    def in_flight(self) -> Round | None:
        rows = self._read(f"SELECT * FROM initiative_rounds WHERE state IN ({_marks(len(IN_FLIGHT))}) "
                          "ORDER BY created_at LIMIT 1", IN_FLIGHT)
        return _round(rows[0]) if rows else None

    def last_round_at(self) -> float:
        rows = self._read("SELECT MAX(finished_at) AS at FROM initiative_rounds WHERE admission_id IS NOT NULL")
        return rows[0]["at"] or 0.0

    def claim_round(self, round_id: str, notice: str, chat_id: str, keys: Sequence[str], now: float) -> None:
        with self._write() as conn:
            conn.execute(
                "INSERT INTO initiative_rounds (round_id, state, attempt, notice, chat_id, created_at) "
                "VALUES (?, 'claimed', 1, ?, ?, ?)", (round_id, notice, chat_id, now))
            conn.execute(f"UPDATE initiative_signals SET state = 'claimed', round_id = ? "
                         f"WHERE state = 'pending' AND key IN ({_marks(len(keys))})", (round_id, *keys))

    def round_signals(self, round_id: str) -> list[Signal]:
        return [_pending(r).signal for r in self._read(
            "SELECT * FROM initiative_signals WHERE round_id = ? ORDER BY received_at, key", (round_id,))]

    def mark_admitted(self, round_id: str, admission_id: str, now: float) -> None:
        with self._write() as conn:
            conn.execute("UPDATE initiative_rounds SET state = 'admitted', admission_id = ?, admitted_at = ? "
                         "WHERE round_id = ? AND state = 'claimed'", (admission_id, now, round_id))

    def retry_round(self, round_id: str) -> None:
        with self._write() as conn:
            conn.execute("UPDATE initiative_rounds SET state = 'claimed', attempt = attempt + 1, "
                         "admission_id = NULL, admitted_at = NULL WHERE round_id = ?", (round_id,))

    def release_round(self, round_id: str, now: float) -> None:
        with self._write() as conn:
            conn.execute("UPDATE initiative_signals SET state = 'pending', round_id = NULL "
                         "WHERE round_id = ? AND state = 'claimed'", (round_id,))
            conn.execute("UPDATE initiative_rounds SET state = 'failed', finished_at = ? WHERE round_id = ?",
                         (now, round_id))

    def finish_round(self, round_id: str, state: RoundState, now: float, *, summary: str | None = None,
                     offer_id: str | None = None, stories: Sequence[str] = ()) -> None:
        signal_state = {"told": "told", "silent": "silent"}.get(state.value, "dropped")
        with self._write() as conn:
            conn.execute("UPDATE initiative_rounds SET state = ?, finished_at = ?, summary = ?, offer_id = ? "
                         "WHERE round_id = ?", (state.value, now, summary, offer_id, round_id))
            conn.execute("UPDATE initiative_signals SET state = ?, settled_at = ? WHERE round_id = ? "
                         "AND state = 'claimed'", (signal_state, now, round_id))
            if state is RoundState.TOLD and summary:
                for story in stories:
                    conn.execute(
                        "INSERT INTO initiative_stories (story, told_at, summary, times) VALUES (?, ?, ?, 1) "
                        "ON CONFLICT(story) DO UPDATE SET told_at = excluded.told_at, summary = excluded.summary, "
                        "times = times + 1", (story, now, summary))

    def stories(self, names: Sequence[str]) -> dict[str, Story]:
        if not names:
            return {}
        rows = self._read(f"SELECT * FROM initiative_stories WHERE story IN ({_marks(len(names))})", tuple(names))
        return {r["story"]: Story(r["story"], r["told_at"], r["summary"], r["times"]) for r in rows}

    def recent_told(self, limit: int) -> list[Round]:
        return [_round(r) for r in self._read(
            "SELECT * FROM initiative_rounds WHERE state = 'told' ORDER BY finished_at DESC LIMIT ?", (limit,))]

    def recent_stories(self, limit: int) -> list[Story]:
        return [Story(r["story"], r["told_at"], r["summary"], r["times"]) for r in self._read(
            "SELECT * FROM initiative_stories ORDER BY told_at DESC LIMIT ?", (limit,))]

    def counts(self) -> dict[str, int]:
        return {r["state"]: r["n"] for r in self._read(
            "SELECT state, COUNT(*) AS n FROM initiative_signals GROUP BY state")}

    def maintain(self, now: float) -> None:
        with self._write() as conn:
            last = conn.execute("SELECT value FROM initiative_meta WHERE name = 'maintained_at'").fetchone()
            if last is not None and now - last["value"] < MAINTENANCE_SECONDS:
                return
            cutoff = now - RETENTION_SECONDS
            conn.execute("DELETE FROM initiative_signals WHERE state IN ('told', 'silent', 'dropped') "
                         "AND settled_at < ?", (cutoff,))
            conn.execute("DELETE FROM initiative_rounds WHERE state IN ('told', 'silent', 'failed') "
                         "AND finished_at < ?", (cutoff,))
            conn.execute("DELETE FROM initiative_stories WHERE told_at < ?", (cutoff,))
            conn.execute("INSERT INTO initiative_meta (name, value) VALUES ('maintained_at', ?) "
                         "ON CONFLICT(name) DO UPDATE SET value = excluded.value", (now,))
