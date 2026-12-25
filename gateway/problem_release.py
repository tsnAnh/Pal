from __future__ import annotations

import json
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from gateway.problem_reports import Platform

REPO = "tsnAnh/Pal"
WORKFLOW = ".github/workflows/release-fix.yml"
ARTIFACT = "release-result"
GH_TIMEOUT_SECONDS = 120

Gh = Callable[..., str]


class ReleaseUnreadable(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Result:
    fix: str
    reports: tuple[int, ...]
    builds: dict[Platform, str]
    failed: str | None


def _gh(*args: str) -> str:
    done = subprocess.run(["gh", *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=GH_TIMEOUT_SECONDS, check=False)
    if done.returncode:
        raise ReleaseUnreadable(f"gh {args[0]} {args[1]} exited {done.returncode}")
    return done.stdout


def parse(text: str) -> Result:
    try:
        raw = json.loads(text)
        return Result(str(raw["fix"]), tuple(int(n) for n in raw["reports"]),
                      {Platform(p): str(build) for p, build in raw["builds"].items()},
                      None if raw["failed"] is None else str(raw["failed"]))
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ReleaseUnreadable(f"the release result is malformed ({type(exc).__name__})") from exc


def read_run(run_id: int, gh: Gh = _gh) -> Result:
    """The result of a release-fix run, only for a fix that merged into main and that this workflow built.

    The route that wakes this carries an HMAC only the repository's own workflow holds, so a pull request from a
    fork cannot send it; this still refuses a run of another workflow and a result whose fix is no merge into main.
    """
    run = json.loads(gh("api", f"repos/{REPO}/actions/runs/{run_id}"))
    if str(run.get("path", "")).split("@")[0] != WORKFLOW or run.get("event") != "pull_request":
        raise ReleaseUnreadable(f"run {run_id} is not a {WORKFLOW} run")
    with tempfile.TemporaryDirectory(prefix="problem-release-") as scratch:
        gh("run", "download", str(run_id), "--repo", REPO, "--name", ARTIFACT, "--dir", scratch)
        result = parse((Path(scratch) / f"{ARTIFACT}.json").read_text(encoding="utf-8-sig"))
    pulls = json.loads(gh("api", f"repos/{REPO}/commits/{result.fix}/pulls"))
    if not any(p.get("merged_at") and p["base"]["ref"] == "main" and p.get("merge_commit_sha") == result.fix
               for p in pulls):
        raise ReleaseUnreadable(f"run {run_id} names a fix that is no merge into main")
    return result
