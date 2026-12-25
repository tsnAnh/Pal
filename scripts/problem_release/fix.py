from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

REPORT_LINE = re.compile(r"^Problem-report:[ \t]*#?(\d+)[ \t]*$", re.MULTILINE)
CASE_DIR = "tests/replay/cases/"
APP_DIR = "apps/apple/"


@dataclass(frozen=True, slots=True)
class Fix:
    reports: tuple[int, ...]
    cases: tuple[str, ...]


def fix_of(pull_request: Mapping, changed: Iterable[str]) -> Fix | None:
    """The reports a merged pull request fixes, or None when it is no report fix that ships in the apps.

    A fix names its reports in its body (``Problem-report: 12``, numbers only: the repository is public) and
    carries the replay case that was red before it, so a merge that fixes nothing a sender reported uploads nothing.
    """
    if not pull_request.get("merged") or pull_request.get("base", {}).get("ref") != "main":
        return None
    reports = tuple(sorted({int(n) for n in REPORT_LINE.findall(pull_request.get("body") or "")}))
    paths = tuple(changed)
    cases = tuple(p for p in paths if p.startswith(CASE_DIR) and p.endswith(".json"))
    if not reports or not cases or not any(p.startswith(APP_DIR) for p in paths):
        return None
    return Fix(reports, cases)
