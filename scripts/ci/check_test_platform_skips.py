#!/usr/bin/env python3
"""Fail when a test gates on the host OS with a skip instead of ``@pytest.mark.platforms(...)``.

tests/AGENTS.md § Don't fake the host OS: a ``skipif``/``skip`` keyed on ``sys.platform``,
``os.name`` or ``platform.system()`` hides the test from the OS lane that would run it. Use
``@pytest.mark.platforms("linux", "macos", "windows", "posix", ...)``.

Flags, per tracked ``tests/**/*.py``:
  - ``skipif`` / ``skipIf`` / ``skipUnless`` / ``skip`` calls whose arguments read one of those
  - ``if <host check>: pytest.skip(...)`` blocks

``scripts/ci/test_platform_skips_baseline.json`` maps each file to the violations it already had
when this landed. A file may only go down: exceeding its count fails, and a stale (too high)
count fails too so the ratchet tightens. Regenerate with ``--write-baseline`` only to lower it.

Run: python scripts/ci/check_test_platform_skips.py [repo_root] [--write-baseline]
"""

from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import Path

BASELINE_PATH = Path("scripts/ci/test_platform_skips_baseline.json")
SKIP_NAMES = frozenset({"skipif", "skipIf", "skipUnless", "skip"})
HOST_READS = ("sys.platform", "os.name", "platform.system")


def _dotted(node: ast.expr) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{_dotted(node.value)}.{node.attr}"
    return ""


def _reads_host(node: ast.AST) -> bool:
    for sub in ast.walk(node):
        if isinstance(sub, ast.Attribute):
            if _dotted(sub) in ("sys.platform", "os.name", "platform.system"):
                return True
    return False


def _skip_name(func: ast.expr) -> str | None:
    name = func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else None
    return name if name in SKIP_NAMES else None


def _calls_skip(body: list[ast.stmt]) -> bool:
    return any(
        isinstance(sub, ast.Call) and _skip_name(sub.func) in ("skip",)
        for stmt in body
        for sub in ast.walk(stmt)
    )


def find_violations(source: str) -> list[int]:
    """Return the line numbers of host-keyed skips in *source*."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return []
    lines: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _skip_name(node.func):
            args = [*node.args, *(kw.value for kw in node.keywords if kw.arg != "reason")]
            if any(_reads_host(a) for a in args):
                lines.append(node.lineno)
        elif isinstance(node, ast.If) and _reads_host(node.test) and _calls_skip(node.body):
            lines.append(node.lineno)
    return sorted(set(lines))


def scan(repo_root: Path) -> dict[str, list[int]]:
    proc = subprocess.run(
        ["git", "ls-files", "-z", "--", "tests"], cwd=repo_root, capture_output=True, check=True,
    )
    hits: dict[str, list[int]] = {}
    for rel in sorted(r for r in proc.stdout.decode("utf-8").split("\0") if r.endswith(".py")):
        try:
            text = (repo_root / rel).read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        if "skip" not in text or not any(h in text for h in HOST_READS):
            continue
        found = find_violations(text)
        if found:
            hits[rel] = found
    return hits


def load_baseline(repo_root: Path) -> dict[str, int]:
    try:
        return json.loads((repo_root / BASELINE_PATH).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def main(argv: list[str]) -> int:
    args = [a for a in argv[1:] if not a.startswith("--")]
    repo_root = Path(args[0]).resolve() if args else Path(__file__).resolve().parents[2]
    if not repo_root.is_dir():
        print(f"error: no such directory: {repo_root}", file=sys.stderr)
        return 2
    hits = scan(repo_root)
    if "--write-baseline" in argv:
        data = {rel: len(lines) for rel, lines in sorted(hits.items())}
        (repo_root / BASELINE_PATH).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        return 0
    baseline = load_baseline(repo_root)
    failed = False
    for rel, lines in sorted(hits.items()):
        allowed = baseline.get(rel, 0)
        if len(lines) > allowed:
            failed = True
            for n in lines:
                print(f"{rel}:{n}: host-keyed skip; use @pytest.mark.platforms(...) ({len(lines)} found, {allowed} allowed)")
        elif len(lines) < allowed:
            failed = True
            print(f"{rel}: baseline allows {allowed} host-keyed skips but {len(lines)} remain — lower the count in {BASELINE_PATH}")
    for rel in sorted(set(baseline) - set(hits)):
        failed = True
        print(f"{rel}: listed in {BASELINE_PATH} but no longer has host-keyed skips — remove the entry")
    if failed:
        print("\ntests/AGENTS.md § Don't fake the host OS: use @pytest.mark.platforms(...), not skipif/skip.", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
