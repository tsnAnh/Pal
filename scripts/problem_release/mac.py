from __future__ import annotations

import json
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass

from .retry import StepFailed, twice

REPO = "tsnAnh/Pal"
WORKFLOW = "release-mac.yml"
TAG_PREFIX = "pal-mac-"
APPEAR_ATTEMPTS = 20
APPEAR_SECONDS = 30
GH_TIMEOUT_SECONDS = 120
GIT_TIMEOUT_SECONDS = 300
WATCH_TIMEOUT_SECONDS = 140 * 60

Gh = Callable[..., str]
Descends = Callable[[str, str], bool]


@dataclass(frozen=True, slots=True)
class Run:
    id: int
    sha: str
    status: str
    conclusion: str | None


def _gh(*args: str) -> str:
    patient = args[:2] == ("run", "watch")
    try:
        done = subprocess.run(["gh", *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=WATCH_TIMEOUT_SECONDS if patient else GH_TIMEOUT_SECONDS, check=False)
    except subprocess.TimeoutExpired as exc:
        raise StepFailed(f"mac {args[0]}") from exc
    if done.returncode:
        raise StepFailed(f"mac {args[0]}")
    return done.stdout


def descends(fix: str, sha: str) -> bool:
    def git(*args: str) -> int:
        return subprocess.run(["git", *args], capture_output=True, check=False, timeout=GIT_TIMEOUT_SECONDS).returncode

    if git("cat-file", "-e", f"{sha}^{{commit}}"):
        git("fetch", "--quiet", "origin", sha)
    return git("merge-base", "--is-ancestor", fix, sha) == 0


def runs(gh: Gh) -> list[Run]:
    listed = json.loads(gh("run", "list", "--repo", REPO, "--workflow", WORKFLOW, "--branch", "main", "--limit", "50",
                           "--json", "databaseId,headSha,status,conclusion"))
    return [Run(r["databaseId"], r["headSha"], r["status"], r["conclusion"] or None) for r in listed]


def containing(fix: str, listed: list[Run], contains: Descends = descends) -> Run | None:
    """The oldest Mac release run whose commit holds *fix*; a run a newer push replaced does not count."""
    live = [r for r in listed if r.conclusion not in {"cancelled", "skipped"} and contains(fix, r.sha)]
    return live[-1] if live else None


def _await_start(fix: str, gh: Gh, contains: Descends, sleep: Callable[[float], None]) -> Run:
    for _ in range(APPEAR_ATTEMPTS):
        if run := containing(fix, runs(gh), contains):
            return run
        sleep(APPEAR_SECONDS)
    raise StepFailed("mac release did not start")


def _failing_step(run_id: int, gh: Gh) -> str:
    jobs = json.loads(gh("run", "view", str(run_id), "--repo", REPO, "--json", "jobs"))["jobs"]
    return next((f"mac {s['name']}" for j in jobs for s in j["steps"] if s["conclusion"] == "failure"), "mac release")


def build_of(sha: str, gh: Gh) -> str:
    tags = gh("api", f"repos/{REPO}/releases", "--paginate", "--jq",
              f'.[] | select(.target_commitish == "{sha}") | .tag_name').split()
    builds = [t.removeprefix(TAG_PREFIX) for t in tags if t.startswith(TAG_PREFIX)]
    if not builds:
        raise StepFailed("mac release has no build")
    return builds[0]


def released(fix: str, gh: Gh = _gh, contains: Descends = descends,
             sleep: Callable[[float], None] = time.sleep) -> str:
    """The Mac build number of the release that holds *fix*; a failed run is rerun once before it fails the fix."""
    start = _await_start(fix, gh, contains, sleep)

    def attempt() -> str:
        gh("run", "watch", str(start.id), "--repo", REPO, "--interval", "30")
        run = next(r for r in runs(gh) if r.id == start.id)
        if run.conclusion != "success":
            raise StepFailed(_failing_step(run.id, gh))
        return build_of(run.sha, gh)

    return twice(attempt, lambda: gh("run", "rerun", str(start.id), "--repo", REPO, "--failed"))
