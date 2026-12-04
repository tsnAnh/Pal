from __future__ import annotations

import re

from gateway.initiative.collectors._support import safe_text

_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_STAMP = re.compile(r"^\d{4}-\d\d-\d\dT[\d:.]+Z ?")
_PYTEST = re.compile(r"^(?:FAILED|ERROR) (\S+?::\S+)")
_GO = re.compile(r"^\s*--- FAIL: (\S+)")
_JS = re.compile(r"^\s*(?:✕|✖|×)\s+(.+?)(?:\s+\(\d+\s*ms\))?$|^\s*●\s+(.+?)$")
_ERROR = re.compile(r"^(?:##\[error\]|error[: ]|Error: |E\s{3}\w*Error)\s*(.*)", re.IGNORECASE)
_COUNTS = re.compile(r"(\d+) failed(?:, (\d+) passed)?|Tests:\s+(\d+) failed")
MAX_NAMES = 5
MAX_ERRORS = 3


def summarize_failure(log: str) -> list[str]:
    lines = [_STAMP.sub("", _ANSI.sub("", raw)).rstrip() for raw in log.splitlines()]
    names: list[str] = []
    errors: list[str] = []
    counts = ""
    for line in lines:
        for pattern in (_PYTEST, _GO, _JS):
            found = pattern.match(line)
            if found:
                name = next(g for g in found.groups() if g)
                if name not in names:
                    names.append(name)
                break
        else:
            error = _ERROR.match(line)
            if error and error.group(1).strip() and len(errors) < MAX_ERRORS and error.group(1) not in errors:
                errors.append(error.group(1))
        match = _COUNTS.search(line)
        if match:
            counts = line.strip("= ")
    out: list[str] = []
    if names:
        shown = ", ".join(names[:MAX_NAMES]) + (f" and {len(names) - MAX_NAMES} more" if len(names) > MAX_NAMES else "")
        out.append(f"Failing tests ({len(names)}): {safe_text(shown, 160)}")
    if counts:
        out.append(f"Result: {safe_text(counts, 100)}")
    if not names and errors:
        out.append("First errors: " + safe_text(" | ".join(errors), 200))
    return out
