from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

KNOWN_BLACK_BOX_VERSION = 1


class Missing(Exception):
    def __init__(self, part: str, why: str):
        super().__init__(f"{part}: {why}")
        self.part = part
        self.why = why


@dataclass(frozen=True, slots=True)
class Entry:
    t: int
    kind: str
    data: dict


@dataclass(frozen=True, slots=True)
class Mark:
    kind: str
    at: int
    key: str | None
    detail_ms: int | None


@dataclass(frozen=True, slots=True)
class BlackBox:
    version: int
    duration_ms: int
    entries: tuple[Entry, ...]
    marks: tuple[Mark, ...]


@dataclass(frozen=True, slots=True)
class Report:
    ref: str
    black_box: BlackBox
    problem: tuple | None = None


def parse_black_box(text: str) -> BlackBox:
    try:
        raw = json.loads(text)
    except (TypeError, ValueError) as exc:
        raise Missing("black box", "the recording is not readable JSON") from exc
    if not isinstance(raw, dict) or not isinstance(raw.get("version"), int):
        raise Missing("black box", "the recording has no version")
    if raw["version"] > KNOWN_BLACK_BOX_VERSION or raw["version"] < 1:
        raise Missing("black box", f"version {raw['version']} is not one this tool reads "
                                   f"(it reads 1 to {KNOWN_BLACK_BOX_VERSION})")
    if not isinstance(raw.get("entries"), list):
        raise Missing("black box", "the recording has no event list")
    entries = tuple(entry for item in raw["entries"] if (entry := _entry(item)) is not None)
    if raw["entries"] and not entries:
        raise Missing("black box", "no event in the recording is readable")
    marks = tuple(mark for item in raw.get("marks") or () if (mark := _mark(item)) is not None)
    duration = raw.get("durationMs")
    return BlackBox(raw["version"], duration if isinstance(duration, int) else max((e.t for e in entries), default=0),
                    entries, marks)


def _entry(item) -> Entry | None:
    if not isinstance(item, dict) or not isinstance(item.get("t"), int):
        return None
    event = item.get("event")
    if not isinstance(event, dict) or len(event) != 1:
        return None
    ((kind, data),) = event.items()
    return Entry(item["t"], kind, data if isinstance(data, dict) else {})


def _mark(item) -> Mark | None:
    if not isinstance(item, dict) or not isinstance(item.get("kind"), str) or not isinstance(item.get("at"), int):
        return None
    detail = item.get("detailMs")
    return Mark(item["kind"], item["at"], item.get("key") if isinstance(item.get("key"), str) else None,
                detail if isinstance(detail, int) else None)


def from_file(path: Path) -> Report:
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise Missing("report", f"{path.name} cannot be read as JSON") from exc
    if isinstance(raw, dict) and "black_box" in raw:
        body = raw["black_box"]
        problem = raw.get("problem")
        key = tuple(problem.get(name) for name in ("source", "method", "reason", "code")) if isinstance(problem, dict) else None
        return Report(path.stem, parse_black_box(body if isinstance(body, str) else json.dumps(body)), key)
    return Report(path.stem, parse_black_box(json.dumps(raw)))


def from_store(number: int, root: Path | None = None) -> Report:
    from gateway import problem_reports

    stored = problem_reports.fetch(number, root=root)
    if stored is None:
        raise Missing("report", f"no report {number} in the store (unknown or expired)")
    problem = None if stored.problem is None else (stored.problem.source, stored.problem.method, stored.problem.reason,
                                                   stored.problem.code)
    return Report(str(number), parse_black_box(stored.black_box), problem)
