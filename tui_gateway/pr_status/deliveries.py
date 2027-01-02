from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from hermes_constants import get_process_hermes_home
from utils.files import atomic_write_text

logger = logging.getLogger(__name__)

FILE_NAME = "github_deliveries.json"
EVENTS = frozenset({"pull_request", "check_run", "check_suite"})
KEPT_EVENTS = 200
COVERED_SECONDS = 30 * 24 * 3600.0
_write_lock = threading.Lock()


@dataclass(frozen=True, slots=True)
class Delivery:
    seq: int
    repo: str
    numbers: frozenset[int]
    shas: frozenset[str]


@dataclass(frozen=True, slots=True)
class DeliveryLog:
    seq: int
    repos: Mapping[str, float]
    events: tuple[Delivery, ...]

    def after(self, seq: int) -> tuple[Delivery, ...]:
        return tuple(event for event in self.events if event.seq > seq)

    def covers(self, repo: str, now: float) -> bool:
        seen = self.repos.get(repo.lower())
        return seen is not None and now - seen < COVERED_SECONDS


def log_home() -> Path:
    return get_process_hermes_home()


def path_for(home: Path) -> Path:
    return Path(home) / FILE_NAME


def _mapping(value: object) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _parse(event: str, payload: Mapping[str, Any]) -> tuple[str, set[int], set[str]] | None:
    if event not in EVENTS:
        return None
    repo = _mapping(payload.get("repository")).get("full_name")
    if not isinstance(repo, str) or "/" not in repo:
        return None
    if event == "pull_request":
        pull = _mapping(payload.get("pull_request"))
        number, sha = pull.get("number"), _mapping(pull.get("head")).get("sha")
        return repo.lower(), {number} if isinstance(number, int) else set(), {sha} if isinstance(sha, str) else set()
    body = _mapping(payload.get(event))
    sha = body.get("head_sha")
    numbers = {pull.get("number") for pull in body.get("pull_requests") or () if isinstance(pull, Mapping)}
    return repo.lower(), {n for n in numbers if isinstance(n, int)}, {sha} if isinstance(sha, str) else set()


def read(home: Path) -> DeliveryLog:
    try:
        raw = json.loads(path_for(home).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return DeliveryLog(0, {}, ())
    raw = _mapping(raw)
    events = tuple(
        Delivery(int(row["seq"]), str(row["repo"]), frozenset(row.get("numbers") or ()), frozenset(row.get("shas") or ()))
        for row in raw.get("events") or () if isinstance(row, Mapping) and isinstance(row.get("seq"), int))
    repos = {str(repo): float(at) for repo, at in _mapping(raw.get("repos")).items() if isinstance(at, (int, float))}
    seq = raw.get("seq")
    return DeliveryLog(seq if isinstance(seq, int) else 0, repos, events)


def note(home: Path, event: str, payload: object) -> bool:
    parsed = _parse(event, _mapping(payload))
    if parsed is None:
        return False
    repo, numbers, shas = parsed
    with _write_lock:
        log = read(home)
        seq = log.seq + 1
        rows = [{"seq": e.seq, "repo": e.repo, "numbers": sorted(e.numbers), "shas": sorted(e.shas)} for e in log.events]
        rows = [*rows, {"seq": seq, "repo": repo, "numbers": sorted(numbers), "shas": sorted(shas)}][-KEPT_EVENTS:]
        try:
            atomic_write_text(path_for(home), json.dumps(
                {"seq": seq, "repos": {**log.repos, repo: time.time()}, "events": rows}), fsync=False)
        except OSError as exc:
            logger.warning("github delivery note not written (%s)", type(exc).__name__)
            return False
    return True
