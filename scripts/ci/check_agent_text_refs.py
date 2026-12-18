#!/usr/bin/env python3
"""Fail when agent-facing text names a repo path or a UI test that does not exist.

Agent text (AGENTS.md, CLAUDE.md, REVIEW.md, STYLE.md and the project skills under
.agents/skills) is read as fact. A path or ``Class/testName`` that was renamed or deleted sends
an agent after code that is gone, and no reviewer re-reads the prose when the code moves.

Checked, in backticks only:
  * a repo-relative path whose first segment is a top-level tracked entry (``tools/registry.py``,
    ``apps/apple/UITests``). ``tools/x`` also passes when ``tools/x.py`` or the directory exists.
  * ``Class/testName`` in the verify-ios skill, which must be a ``func`` in apps/apple/UITests.
  * a skill ``features/*.md`` file (README excluded) keeps the entry contract its README states:
    four H2 sections in a fixed order.

Kit-managed files (.agents/dispatch.*, .agents/review-bot-patterns.md, .agents/hooks) are not read.

Exit codes: 0 = every reference resolves, 1 = stale references (file:line and token printed).
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path, PurePosixPath

AGENT_TEXT = re.compile(r"(^|/)(AGENTS|CLAUDE|REVIEW|STYLE)\.md$|^\.agents/skills/.*\.md$")
TOKEN = re.compile(r"`([A-Za-z0-9_.][A-Za-z0-9_./-]*)(?::\d+)?`")
TEST_REF = re.compile(r"`([A-Z][A-Za-z0-9]*Tests)/(test[A-Za-z0-9_]+)`")
PATH_EXTENSIONS = {".py", ".ts", ".tsx", ".mjs", ".md", ".json", ".yml", ".yaml", ".sh", ".swift", ".toml", ".txt", ".cfg", ".tla"}
ILLUSTRATIVE = {"tools/your_tool.py"}
FEATURE_FILE = re.compile(r"^\.agents/skills/[^/]+/features/(?!README\.md$)[^/]+\.md$")
FEATURE_SECTIONS = ("Sub-features", "How to get to it (user POV)", "Driving it with", "Gotchas")


def _git_files(repo: Path) -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "-z"], cwd=repo, capture_output=True, check=True, stdin=subprocess.DEVNULL, timeout=60
    ).stdout.decode("utf-8")
    return [p for p in out.split("\0") if p]


def _resolves(token: str, files: set[str], dirs: set[str], doc: str) -> bool:
    token = token.removeprefix("./").rstrip("/")
    here = str(PurePosixPath(doc).parent)
    for cand in (token, f"{here}/{token}" if here != "." else token):
        if cand in files or cand in dirs or f"{cand}.py" in files:
            return True
    return False


def main(repo: Path) -> int:
    files = _git_files(repo)
    fileset = set(files)
    dirs = {str(p) for f in files for p in PurePosixPath(f).parents if str(p) != "."}
    top = {f.split("/", 1)[0] for f in files}
    ui_tests = "\n".join(
        (repo / f).read_text(encoding="utf-8-sig") for f in files if f.startswith("apps/apple/UITests/") and f.endswith(".swift")
    )
    problems = []
    for doc in filter(AGENT_TEXT.search, files):
        lines = (repo / doc).read_text(encoding="utf-8-sig").splitlines()
        if FEATURE_FILE.match(doc):
            sections = [line[3:] for line in lines if line.startswith("## ")]
            if len(sections) != len(FEATURE_SECTIONS) or not all(s.startswith(w) for s, w in zip(sections, FEATURE_SECTIONS)):
                problems.append(f"{doc}:1: H2 sections must be {', '.join(FEATURE_SECTIONS)} in that order, found {sections}")
        for number, line in enumerate(lines, 1):
            for match in TEST_REF.finditer(line):
                cls, name = match.groups()
                if not re.search(rf"\bfunc {name}\b", ui_tests):
                    problems.append(f"{doc}:{number}: test `{cls}/{name}` is not a func in apps/apple/UITests")
            for match in TOKEN.finditer(line):
                token = match.group(1)
                path = token.removeprefix("./").rstrip("/")
                if "/" not in path and path not in top:
                    continue
                if path.split("/", 1)[0] not in top or "/build/" in f"/{path}/" or token in ILLUSTRATIVE:
                    continue
                if "/" in path and "." in PurePosixPath(path).name and PurePosixPath(path).suffix not in PATH_EXTENSIONS:
                    continue
                if not _resolves(token, fileset, dirs, doc):
                    problems.append(f"{doc}:{number}: `{token}` does not exist")
    for problem in problems:
        print(problem)
    if problems:
        print("Fix or delete the reference; prose that names code that is gone misleads every agent that reads it.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[2]))
