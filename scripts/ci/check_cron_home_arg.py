#!/usr/bin/env python3
"""Fail when cron in-flight bookkeeping loses its profile home.

cron/AGENTS.md (per-profile process assumptions): one process ticks N homes, so
``is_job_running`` and ``release_running_job`` must be told the home they answer for, and a
home is never rebuilt from an in-flight key half (``Path(key[0])``: the key is normcased; use
``_inflight_home_path``).

Flags, in every tracked non-test .py:
  - a call to ``is_job_running(`` / ``release_running_job(`` without a ``home=`` keyword
  - ``Path(key[0])`` (also ``PurePath``/``pathlib.Path``) on a name that is or ends in ``key``

``_BASELINE`` lists ``path:callee`` entries already violating when this landed; a stale entry
fails the check.

Run: python scripts/ci/check_cron_home_arg.py [repo_root]
"""

from __future__ import annotations

import ast
import re
import subprocess
import sys
from pathlib import Path

HOME_CALLS = frozenset({"is_job_running", "release_running_job"})
PATH_CTORS = frozenset({"Path", "PurePath"})
KEY_HALF_HINT = re.compile(r"(?i)Path\(\s*\w*key\[0\]")

_BASELINE = frozenset(
    {
        "cron/jobs.py:is_job_running",
        "tools/cronjob_tools.py:is_job_running",
        "tools/cronjob_tools.py:release_running_job",
    }
)


def _callee(func: ast.expr) -> str | None:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def _is_key_half(arg: ast.expr) -> bool:
    if not (isinstance(arg, ast.Subscript) and isinstance(arg.value, ast.Name)):
        return False
    index = arg.slice
    name = arg.value.id.lower()
    return isinstance(index, ast.Constant) and index.value == 0 and (name == "key" or name.endswith("_key"))


def find_violations(source: str) -> list[tuple[int, str, str]]:
    """Return ``(lineno, callee, message)`` for each violation in *source*."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return []
    out: list[tuple[int, str, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = _callee(node.func)
        if name in HOME_CALLS:
            if not any(kw.arg == "home" for kw in node.keywords):
                out.append((node.lineno, name, f"{name}() without home="))
        elif name in PATH_CTORS and node.args and _is_key_half(node.args[0]):
            out.append((node.lineno, "Path(key[0])", "Path(key[0]) on an in-flight key; use _inflight_home_path"))
    return out


def _is_test_path(rel: str) -> bool:
    parts = rel.split("/")
    return parts[0] == "tests" or parts[-1].startswith("test_") or parts[-1] == "conftest.py"


def tracked_sources(repo_root: Path) -> list[str]:
    proc = subprocess.run(
        ["git", "ls-files", "-z", "--", "*.py"],
        cwd=repo_root, capture_output=True, check=True,
    )
    rels = proc.stdout.decode("utf-8").split("\0")
    return sorted(r for r in rels if r and not _is_test_path(r))


def scan(repo_root: Path) -> dict[str, list[tuple[int, str, str]]]:
    hits: dict[str, list[tuple[int, str, str]]] = {}
    for rel in tracked_sources(repo_root):
        try:
            text = (repo_root / rel).read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        if not (any(c in text for c in HOME_CALLS) or KEY_HALF_HINT.search(text)):
            continue
        found = find_violations(text)
        if found:
            hits[rel] = found
    return hits


def main(argv: list[str]) -> int:
    repo_root = Path(argv[1]).resolve() if len(argv) > 1 else Path(__file__).resolve().parents[2]
    if not repo_root.is_dir():
        print(f"error: no such directory: {repo_root}", file=sys.stderr)
        return 2
    hits = scan(repo_root)
    seen = {f"{rel}:{callee}" for rel, found in hits.items() for _, callee, _ in found}
    failed = False
    for rel, found in sorted(hits.items()):
        for lineno, callee, message in found:
            if f"{rel}:{callee}" not in _BASELINE:
                failed = True
                print(f"{rel}:{lineno}: {message}")
    tracked = set(tracked_sources(repo_root))
    for entry in sorted(e for e in _BASELINE - seen if e.split(":", 1)[0] in tracked):
        failed = True
        print(f"{entry}: listed in _BASELINE but no longer violates — remove the entry")
    if failed:
        print(
            "\nPass the home the claim belongs to (cron/AGENTS.md § Per-profile process assumptions).",
            file=sys.stderr,
        )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
