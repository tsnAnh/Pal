from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

_FAILED_LINE = re.compile(r"^(?:FAILED|ERROR) (tests/[^\n]*?\.py(?:::[^\n]*?)?)(?: - .*)?$", re.MULTILINE)


@dataclass(frozen=True)
class FileFailure:
    file: str
    output: str


@dataclass(frozen=True)
class Verdict:
    new: tuple[str, ...]
    unattributed: tuple[str, ...]
    known: tuple[str, ...]
    fixed: tuple[str, ...]

    @property
    def ok(self) -> bool:
        return not (self.new or self.unattributed or self.fixed)


def load_known_failures(path: Path) -> dict[str, str]:
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(raw, dict) or not all(isinstance(k, str) and isinstance(v, str) and v.strip() for k, v in raw.items()):
        raise ValueError(f"{path}: expected an object of test id -> root cause (a non-empty string)")
    return raw


def failing_ids(output: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys(m.group(1).strip() for m in _FAILED_LINE.finditer(output)))


def _file_of(test_id: str) -> str:
    return test_id.split("::", 1)[0]


def judge(known: dict[str, str], failures: Iterable[FileFailure], files_run: Iterable[str]) -> Verdict:
    failing: dict[str, None] = {}
    unattributed: list[str] = []
    for failure in failures:
        ids = failing_ids(failure.output)
        if not ids:
            unattributed.append(failure.file)
        failing.update(dict.fromkeys(ids))
    ran = set(files_run)
    return Verdict(
        new=tuple(i for i in failing if i not in known),
        unattributed=tuple(unattributed),
        known=tuple(i for i in failing if i in known),
        fixed=tuple(sorted(i for i in known if _file_of(i) in ran and i not in failing)),
    )


def render(verdict: Verdict, known: dict[str, str]) -> str:
    lines = [f"=== Known failures: {len(verdict.known)} still red, {len(verdict.new)} new, "
             f"{len(verdict.fixed)} fixed, {len(verdict.unattributed)} files without a test id ==="]
    if verdict.known:
        lines.append("Known red (tests/ci/known_failures.json), not gating:")
        lines.extend(f"  {i}  [{known[i]}]" for i in verdict.known)
    if verdict.new:
        lines.append("NEW failures, not in tests/ci/known_failures.json:")
        lines.extend(f"  {i}" for i in verdict.new)
    if verdict.unattributed:
        lines.append("Files that failed without naming a test (crash, timeout, import error outside collection):")
        lines.extend(f"  {f}" for f in verdict.unattributed)
    if verdict.fixed:
        lines.append("Known failures that now pass: delete these entries from tests/ci/known_failures.json:")
        lines.extend(f"  {i}" for i in verdict.fixed)
    return "\n".join(lines)
