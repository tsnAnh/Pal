from __future__ import annotations

import builtins
import hashlib
import json
import logging
import re
import threading
import time
import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict, replace
from pathlib import Path
from typing import Optional

from agent.redact import redact_sensitive_text
from hermes_constants import get_hermes_home, mkdir_under_hermes_home
from tools.owner_decisions.matching import relevant, topic_key
from tools.owner_decisions.model import (
    MAX_TEXT_CHARS, MAX_TOPIC_CHARS, Decision, DecisionRefused, NewDecision, Scope, Status,
)
from tools.skill_usage import skill_file_lock
from approval.threat_patterns import scan_for_threats
from utils import atomic_json_write

logger = logging.getLogger(__name__)

MAX_ACTIVE = 300
MAX_SUPERSEDED = 300
MAX_APPLIED = 2000
_LATEST_SAID_AT = 1e10
_SPOKEN_SECRET = re.compile(
    r"\b(?:password|passcode|passphrase|pin|secret|token|api[ -]?key|mật khẩu)s?\s*(?:is\b|are\b|là\b|=|:)"
    r"\s*(?=\S*\d)\S{4,}", re.IGNORECASE)
_thread_lock = threading.Lock()


def _one_line(value: str) -> str:
    return " ".join(str(value or "").split())


def _same(first: str, second: str) -> bool:
    return _one_line(first).casefold() == _one_line(second).casefold()


def _clipped(value: str, limit: int) -> str:
    return value if len(value) <= limit else value[:limit - 1].rstrip() + "…"


def _checked(new: NewDecision) -> NewDecision:
    text, topic, source = _one_line(new.text), _one_line(new.topic), _one_line(new.source)
    if not (text and topic and source):
        raise DecisionRefused("a decision needs its text, a topic and a source")
    for part in (text, topic):
        if redact_sensitive_text(part, force=True, keep_phone_numbers=True) != part or _SPOKEN_SECRET.search(part):
            raise DecisionRefused("this looks like it holds a credential, so it was not saved")
        if scan_for_threats(part, scope="strict"):
            raise DecisionRefused("this reads like an instruction injection, so it was not saved")
    return replace(new, text=_clipped(text, MAX_TEXT_CHARS), topic=_clipped(topic, MAX_TOPIC_CHARS), source=source)


def _parse(row: object) -> Decision:
    if not isinstance(row, dict):
        raise ValueError("an owner decision row is not an object")
    try:
        decision = Decision(**{**row, "scope": Scope(row.get("scope")), "status": Status(row.get("status"))})
    except TypeError as exc:
        raise ValueError("an owner decision has the wrong fields") from exc
    strings = (decision.id, decision.text, decision.topic, decision.source)
    if not (all(isinstance(value, str) for value in strings) and isinstance(decision.said_at, (int, float))
            and 0 <= decision.said_at < _LATEST_SAID_AT and isinstance(decision.supersedes, (str, type(None)))):
        raise ValueError("an owner decision has the wrong field types")
    return decision


def _newest_first(decisions: Sequence[Decision]) -> list[Decision]:
    return [d for _, d in sorted(enumerate(decisions), key=lambda pair: (pair[1].said_at, pair[0]), reverse=True)]


def _capped(decisions: list[Decision]) -> list[Decision]:
    kept: set[str] = set()
    for status, limit in ((Status.ACTIVE, MAX_ACTIVE), (Status.SUPERSEDED, MAX_SUPERSEDED)):
        kept.update(d.id for d in _newest_first([d for d in decisions if d.status is status])[:limit])
    return [d for d in decisions if d.id in kept]


def _says(known: Decision, new: NewDecision) -> bool:
    return _same(known.text, new.text) and topic_key(known.topic) == topic_key(new.topic)


def _applied_key(new: NewDecision) -> str:
    said = "\n".join([new.source, new.text.casefold(), *sorted(topic_key(new.topic))])
    return hashlib.sha256(said.encode("utf-8", "replace")).hexdigest()[:32]


def _added(decisions: list[Decision], new: NewDecision, replaced: Optional[frozenset[str]]) -> Decision:
    """One message may decide two things under one topic, so rows of one source never supersede each other."""
    for known in decisions:
        if known.status is Status.ACTIVE and _says(known, new):
            return known
    olds = [d for d in _newest_first(decisions)
            if d.status is Status.ACTIVE and d.source != new.source
            and (d.id in replaced if replaced is not None
                 else d.scope is new.scope and topic_key(d.topic) == topic_key(new.topic))]
    added = Decision(id=f"od_{uuid.uuid4().hex}", said_at=time.time(), status=Status.ACTIVE,
                     supersedes=olds[0].id if olds else None, **asdict(new))
    old_ids = {d.id for d in olds}
    decisions[:] = [replace(d, status=Status.SUPERSEDED) if d.id in old_ids else d for d in decisions]
    decisions.append(added)
    return added


class DecisionStore:
    def __init__(self, home: Path | str | None = None):
        self.path = Path(home or get_hermes_home()) / "bot_mode" / "owner_decisions.json"

    def list(self, *, include_superseded: bool = False) -> builtins.list[Decision]:
        rows = _newest_first(self._read()[0])
        return rows if include_superseded else [d for d in rows if d.status is Status.ACTIVE]

    def lookup(self, message: str, *, limit: int) -> builtins.list[Decision]:
        return [d for d in self.list() if relevant(d, message)][:limit]

    def store(self, new: NewDecision) -> Optional[Decision]:
        return self._save(new, None)

    def supersede(self, old_ids: Sequence[str], new: NewDecision) -> Optional[Decision]:
        return self._save(new, frozenset(old_ids))

    def revoke(self, decision_id: str) -> bool:
        with self._locked():
            rows, applied = self._read()
            kept = [d for d in rows if d.id != decision_id]
            if len(kept) == len(rows):
                return False
            self._write(kept, applied)
        logger.info("owner decision revoked id=%s", decision_id)
        return True

    def _save(self, new: NewDecision, replaced: Optional[frozenset[str]]) -> Optional[Decision]:
        """Each (source, decision) pair takes effect once, so a redelivered message can neither revive
        a superseded decision nor restore a revoked one. ``None`` means it did and the row is gone."""
        checked = _checked(new)
        key = _applied_key(checked)
        with self._locked():
            rows, applied = self._read()
            if key in applied:
                return next((d for d in _newest_first(rows) if _says(d, checked)), None)
            before = len(rows)
            saved = _added(rows, checked, replaced)
            added = len(rows) != before
            self._write(_capped(rows) if added else rows, [*applied, key][-MAX_APPLIED:])
        if added:
            logger.info("owner decision saved id=%s source=%s supersedes=%s", saved.id,
                        saved.source.split(":", 1)[0], saved.supersedes)
        return saved

    @contextmanager
    def _locked(self) -> Iterator[None]:
        mkdir_under_hermes_home(self.path.parent)
        with _thread_lock, skill_file_lock(self.path.with_name(f"{self.path.name}.lock")):
            yield

    def _read(self) -> tuple[builtins.list[Decision], builtins.list[str]]:
        try:
            raw = self.path.read_text(encoding="utf-8-sig")
        except FileNotFoundError:
            return [], []
        data = json.loads(raw)
        rows, applied = (data.get("decisions"), data.get("applied")) if isinstance(data, dict) else (None, None)
        if not (isinstance(rows, builtins.list) and isinstance(applied, builtins.list)):
            raise ValueError("the owner decision file holds no decision list")
        return [_parse(row) for row in rows], [str(key) for key in applied]

    def _write(self, rows: builtins.list[Decision], applied: builtins.list[str]) -> None:
        atomic_json_write(self.path, {"decisions": [d.public() for d in rows], "applied": applied},
                          mode=0o600, fsync_dir=True)
