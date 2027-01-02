from __future__ import annotations

from collections.abc import Mapping, MutableMapping
from dataclasses import dataclass, replace
from typing import Any

from gateway.initiative.collectors._support import CollectorError, one_line
from gateway.initiative.collectors.github_client import Gh, GithubForbidden, GithubRefused
from gateway.initiative.collectors.github_facts import FAILED, job_id, run_rows
from tui_gateway.pr_status.links import PullRef

TITLE_LIMIT = 200
NAME_LIMIT = 100
_RESULTS = {"success": "passed", "skipped": "skipped", "neutral": "neutral", **dict.fromkeys(FAILED, "failed")}
_DETAIL_KEYS = ("title", "state", "author", "head_branch", "base_branch", "additions", "deletions", "changed_files",
                "merged_at", "closed_at")
_SETTLED_STATES = frozenset({"merged", "closed"})

JobSteps = MutableMapping[tuple[str, int], "str | None"]


@dataclass(frozen=True, slots=True)
class PrRecord:
    ref: PullRef
    access: str = "granted"
    details: Mapping[str, Any] | None = None
    head_sha: str = ""
    checks: Mapping[str, Any] | None = None
    pr_etag: str | None = None
    checks_etag: str | None = None

    @property
    def running(self) -> bool:
        return any(run["result"] == "running" for run in (self.checks or {}).get("runs", ()))

    @property
    def settled(self) -> bool:
        if self.details is None or self.details["state"] not in _SETTLED_STATES or self.checks is None:
            return False
        return (self.checks["complete"] or self.checks["access"] == "denied") and not self.running

    def unread(self) -> PrRecord:
        if self.checks is None or self.settled:
            return self
        return replace(self, checks={**self.checks, "complete": False}, checks_etag=None)

    def wire(self) -> dict[str, Any]:
        item: dict[str, Any] = {"url": self.ref.url, "access": self.access, "repo": None, "number": None,
                                **dict.fromkeys(_DETAIL_KEYS), "checks": None}
        if self.access == "revoked":
            return item
        item.update(repo=self.ref.full_repo, number=self.ref.number, **(self.details or {}), checks=self.checks)
        return item


def _clean(value: object, limit: int) -> str | None:
    return one_line(value, limit) or None


def _mapping(value: object) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _details(body: Mapping[str, Any]) -> dict[str, Any]:
    if body.get("merged") or body.get("merged_at"):
        state = "merged"
    elif body.get("state") == "closed":
        state = "closed"
    else:
        state = "draft" if body.get("draft") else "open"
    return {
        "title": _clean(body.get("title"), TITLE_LIMIT),
        "state": state,
        "author": _clean(_mapping(body.get("user")).get("login"), NAME_LIMIT),
        "head_branch": _clean(_mapping(body.get("head")).get("ref"), NAME_LIMIT),
        "base_branch": _clean(_mapping(body.get("base")).get("ref"), NAME_LIMIT),
        "additions": body.get("additions"),
        "deletions": body.get("deletions"),
        "changed_files": body.get("changed_files"),
        "merged_at": body.get("merged_at"),
        "closed_at": body.get("closed_at"),
    }


def read_pull(gh: Gh, ref: PullRef, previous: PrRecord | None, jobs: JobSteps) -> tuple[PrRecord, bool]:
    previous = previous or PrRecord(ref)
    try:
        reply = gh.get(f"/repos/{ref.full_repo}/pulls/{ref.number}", missing=True,
                       etag=previous.pr_etag if previous.details is not None else None)
    except GithubForbidden:
        return PrRecord(ref, access="revoked"), True
    except GithubRefused:
        raise
    except CollectorError:
        return previous.unread(), False
    if reply.status == 404:
        return PrRecord(ref, access="revoked"), True
    if reply.status == 304:
        current = previous
    elif isinstance(reply.body, Mapping):
        head_sha = str(_mapping(reply.body.get("head")).get("sha") or "")
        same_head = head_sha == previous.head_sha
        current = PrRecord(ref, details=_details(reply.body), head_sha=head_sha, pr_etag=reply.headers.get("etag"),
                           checks=previous.checks if same_head else None,
                           checks_etag=previous.checks_etag if same_head else None)
    else:
        return previous.unread(), False
    return _with_checks(gh, current, jobs), True


def _check_set(record: PrRecord, *, access: str = "granted", complete: bool = False,
               runs: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {"repo": record.ref.full_repo, "head_sha": record.head_sha, "access": access, "complete": complete,
            "runs": runs or []}


def _with_checks(gh: Gh, record: PrRecord, jobs: JobSteps) -> PrRecord:
    if record.settled or not record.head_sha:
        return record
    repo = record.ref.full_repo
    try:
        reply = gh.get(f"/repos/{repo}/commits/{record.head_sha}/check-runs?per_page=100",
                       etag=record.checks_etag if record.checks is not None else None)
    except GithubForbidden:
        return replace(record, checks=_check_set(record, access="denied"), checks_etag=None)
    except GithubRefused:
        raise
    except CollectorError:
        return _unreadable_checks(record)
    if reply.status == 304:
        checks, etag = dict(record.checks or {}), record.checks_etag
    else:
        body = _mapping(reply.body)
        if not isinstance(body.get("check_runs"), list):
            return _unreadable_checks(record)
        rows = run_rows(body)
        total = body.get("total_count")
        checks = _check_set(record, complete=not isinstance(total, int) or total <= len(rows),
                            runs=[_run(row) for row in rows])
        etag = reply.headers.get("etag")
    checks["runs"] = [_with_step(gh, repo, run, jobs) for run in checks["runs"]]
    return replace(record, checks=checks, checks_etag=etag)


def _unreadable_checks(record: PrRecord) -> PrRecord:
    checks = {**record.checks, "complete": False} if record.checks is not None else _check_set(record)
    return replace(record, checks=checks, checks_etag=None)


def _run(row: Mapping[str, Any]) -> dict[str, Any]:
    result = "running" if row.get("status") != "completed" else _RESULTS.get(str(row.get("conclusion")), "unknown")
    job = job_id(row)
    return {"run_id": str(row.get("id")), "name": one_line(row.get("name"), NAME_LIMIT), "step": None,
            "result": result, "log_ref": None if job is None else str(job)}


def _with_step(gh: Gh, repo: str, run: dict[str, Any], jobs: JobSteps) -> dict[str, Any]:
    if run["result"] != "failed" or run["log_ref"] is None or run["step"] is not None:
        return run
    key = (repo, int(run["log_ref"]))
    if key not in jobs:
        try:
            body = _mapping(gh.get(f"/repos/{repo}/actions/jobs/{key[1]}", missing=True).body)
        except GithubForbidden:
            jobs[key] = None
        except GithubRefused:
            raise
        except CollectorError:
            return run
        else:
            if body and body.get("status") != "completed":
                return run
            steps = body.get("steps")
            failed = next((step for step in steps or () if _mapping(step).get("conclusion") in FAILED), None)
            jobs[key] = _clean(failed.get("name"), NAME_LIMIT) if failed else None
    return {**run, "step": jobs.get(key)}
