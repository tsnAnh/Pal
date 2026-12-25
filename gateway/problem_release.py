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
    held: str | None = None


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
                      None if raw["failed"] is None else str(raw["failed"]),
                      None if raw.get("held") is None else str(raw["held"]))
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ReleaseUnreadable(f"the release result is malformed ({type(exc).__name__})") from exc


def read_run(run_id: int, gh: Gh = _gh) -> Result:
    """The result of a release-fix run, only when it ran for the merge into main of the pull request it names.

    A pull_request run carries the pull request's head commit, and none of its ``pull_requests`` once it is
    closed, so the pull request is found from that commit and must have merged into main before the run began.
    The route that calls this also needs an HMAC only the repository's own workflow holds.
    """
    run = json.loads(gh("api", f"repos/{REPO}/actions/runs/{run_id}"))
    if str(run.get("path", "")).split("@")[0] != WORKFLOW or run.get("event") != "pull_request":
        raise ReleaseUnreadable(f"run {run_id} is not a {WORKFLOW} run")
    head = run["head_sha"]
    with tempfile.TemporaryDirectory(prefix="problem-release-") as scratch:
        gh("run", "download", str(run_id), "--repo", REPO, "--name", ARTIFACT, "--dir", scratch)
        result = parse((Path(scratch) / f"{ARTIFACT}.json").read_text(encoding="utf-8-sig"))
    pulls = json.loads(gh("api", f"repos/{REPO}/commits/{head}/pulls"))
    if not any(p.get("merged_at") and p["base"]["ref"] == "main" and p["head"]["sha"] == head
               and p.get("merge_commit_sha") == result.fix and run["created_at"] >= p["merged_at"] for p in pulls):
        raise ReleaseUnreadable(f"run {run_id} did not run for the merge of a pull request into main that made {result.fix[:12]}")
    return result
