from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

REPORT_LINE = re.compile(r"^Problem-report:[ \t]*#?(\d+)[ \t]*\r?$", re.MULTILINE)
CASE_DIR = "tests/replay/cases/"
APP_DIR = "apps/apple/"


@dataclass(frozen=True, slots=True)
class Fix:
    reports: tuple[int, ...]
    cases: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Held:
    reports: tuple[int, ...]
    why: str


def judge(pull_request: Mapping, changed: Iterable[str]) -> Fix | Held | None:
    """What a merged pull request means for the reports it names.

    A fix names its reports in its body (``Problem-report: 12``, numbers only: the repository is public) and
    carries the replay case that was red before it plus an app change. None: it names no report, so nothing is
    owed to anyone. Held: it names a report but cannot be released, and the bot is told why.
    """
    if not pull_request.get("merged") or pull_request.get("base", {}).get("ref") != "main":
        return None
    reports = tuple(sorted({int(n) for n in REPORT_LINE.findall(pull_request.get("body") or "")}))
    if not reports:
        return None
    paths = tuple(changed)
    cases = tuple(p for p in paths if p.startswith(CASE_DIR) and p.endswith(".json"))
    if not cases:
        return Held(reports, f"the fix carries no replay case under {CASE_DIR}")
    if not any(p.startswith(APP_DIR) for p in paths):
        return Held(reports, f"the fix changes nothing under {APP_DIR}, so there is no build to release")
    return Fix(reports, cases)
