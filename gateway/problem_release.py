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
    """The result of a finished release-fix run, only when that run belongs to a merged pull request.

    A run on an unmerged (or forked) pull request can upload an artifact of the same name; the merged pull request
    whose merge commit the run built is what makes the artifact the project's own.
    """
    run = json.loads(gh("api", f"repos/{REPO}/actions/runs/{run_id}"))
    if run.get("path") != WORKFLOW or run.get("event") != "pull_request" or run.get("status") != "completed":
        raise ReleaseUnreadable(f"run {run_id} is not a finished {WORKFLOW} run")
    pulls = run.get("pull_requests") or []
    if not pulls:
        raise ReleaseUnreadable(f"run {run_id} belongs to no pull request of {REPO}")
    pull = json.loads(gh("api", f"repos/{REPO}/pulls/{pulls[0]['number']}"))
    if not pull.get("merged") or pull["base"]["ref"] != "main" or pull.get("merge_commit_sha") != run.get("head_sha"):
        raise ReleaseUnreadable(f"run {run_id} did not build a merge into main")
    with tempfile.TemporaryDirectory(prefix="problem-release-") as scratch:
        gh("run", "download", str(run_id), "--repo", REPO, "--name", ARTIFACT, "--dir", scratch)
        result = parse((Path(scratch) / f"{ARTIFACT}.json").read_text(encoding="utf-8-sig"))
    if result.fix != pull["merge_commit_sha"]:
        raise ReleaseUnreadable(f"run {run_id} names a fix other than the one it merged")
    return result
