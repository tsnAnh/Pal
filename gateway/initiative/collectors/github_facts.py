from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from gateway.initiative.collectors._support import CollectorError, safe_text, signal_text
from gateway.initiative.collectors.github_client import Gh, api_path
from gateway.initiative.collectors.github_logs import summarize_failure
from gateway.initiative.signals import Signal

FAILED = frozenset({"failure", "timed_out", "startup_failure"})
_JOB_URL = re.compile(r"/actions/runs/\d+/job/(\d+)")
_REVIEW_STATES = frozenset({"APPROVED", "CHANGES_REQUESTED"})


def epoch(value: object) -> float:
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except ValueError:
        return 0.0


def _story(repo: str, number: int) -> str:
    return f"github:{repo}#{number}"


def _signal(kind: str, repo: str, number: int, disc: object, lines: list[str], at: float, link: str | None) -> Signal:
    return Signal(key=f"github:{kind}:{repo}#{number}:{disc}", source="github", story=_story(repo, number),
                  text=signal_text(lines), at=at, trusted=False, link=link)


def _title(item: Mapping[str, Any]) -> str:
    return safe_text(item.get("title", ""), 100)


def request_signals(reason: str, repo: str, item: Mapping[str, Any], note: Mapping[str, Any], comment: Mapping[str, Any] | None) -> list[Signal]:
    number, at, link = int(item["number"]), epoch(note.get("updated_at")), item.get("html_url")
    disc = int(at)
    who = safe_text((item.get("user") or {}).get("login", ""), 40)
    if reason == "review_requested":
        size = f"{item.get('changed_files', 0)} files, +{item.get('additions', 0)} -{item.get('deletions', 0)}"
        draft = ", draft" if item.get("draft") else ""
        return [_signal("review_requested", repo, number, disc,
                        [f"Review requested on {repo}#{number}: {_title(item)}", f"Opened by {who} ({size}{draft})"], at, link)]
    if reason in ("mention", "team_mention"):
        speaker = safe_text(((comment or {}).get("user") or {}).get("login", who), 40)
        return [_signal("mention", repo, number, (comment or {}).get("id", disc),
                        [f"{speaker} mentioned you on {repo}#{number}: {_title(item)}",
                         f"Said: {safe_text((comment or {}).get('body') or item.get('body') or '', 200)}"], at, link)]
    if reason == "assign":
        return [_signal("assigned", repo, number, disc, [f"Assigned to you: {repo}#{number} {_title(item)}", f"Opened by {who}"], at, link)]
    return []


def owner_signals(gh: Gh, repo: str, pr: Mapping[str, Any], note: Mapping[str, Any], me: str, comment: Mapping[str, Any] | None,
                  reason: str) -> list[Signal]:
    number, at, link = int(pr["number"]), epoch(note.get("updated_at")), pr.get("html_url")
    head = str((pr.get("head") or {}).get("sha", ""))
    if pr.get("merged"):
        merger = str((pr.get("merged_by") or {}).get("login", ""))
        return [] if merger == me else [_signal(
            "merged", repo, number, str(pr.get("merge_commit_sha", head))[:8],
            [f"{repo}#{number} was merged by {safe_text(merger, 40)}: {_title(pr)}"], at, link)]
    if pr.get("state") != "open":
        return []
    out = _review_signals(gh, repo, pr, me, head, at, link)
    out += _check_signals(gh, repo, pr, head, at, link)
    if comment and (comment.get("user") or {}).get("type") == "User" and comment["user"].get("login") != me and reason != "review_requested":
        out.append(_signal("comment", repo, number, comment.get("id", int(at)), [
            f"{safe_text(comment['user'].get('login'), 40)} commented on {repo}#{number}: {_title(pr)}",
            f"Said: {safe_text(comment.get('body', ''), 200)}"], at, link))
    return out


def latest_reviews(gh: Gh, repo: str, number: int, me: str) -> dict[str, Mapping[str, Any]]:
    reviews = gh.get(f"/repos/{repo}/pulls/{number}/reviews?per_page=100").body or []
    latest: dict[str, Mapping[str, Any]] = {}
    for review in reviews:
        login = str((review.get("user") or {}).get("login", ""))
        if login and login != me and review.get("state") in _REVIEW_STATES | {"DISMISSED"}:
            latest[login] = review
    return {login: r for login, r in latest.items() if r.get("state") in _REVIEW_STATES}


def _review_signals(gh: Gh, repo: str, pr: Mapping[str, Any], me: str, head: str, at: float, link: str | None) -> list[Signal]:
    number = int(pr["number"])
    latest = latest_reviews(gh, repo, number, me)
    asking = [(login, r) for login, r in latest.items() if r["state"] == "CHANGES_REQUESTED"]
    if asking:
        login, review = asking[-1]
        return [_signal("changes_requested", repo, number, review.get("id", head[:8]), [
            f"{safe_text(login, 40)} requested changes on {repo}#{number}: {_title(pr)}",
            f"Said: {safe_text(review.get('body') or 'no comment', 200)}"], at, link)]
    if latest and pr.get("mergeable_state") == "clean" and not pr.get("draft"):
        names = ", ".join(safe_text(login, 30) for login in latest)
        return [_signal("approved", repo, number, head[:8], [
            f"{repo}#{number} is approved by {names}, its checks pass and it can merge: {_title(pr)}"], at, link)]
    return []


def run_rows(body: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [r for r in body.get("check_runs", ()) if isinstance(r, dict)]


def job_id(run: Mapping[str, Any]) -> int | None:
    match = _JOB_URL.search(str(run.get("details_url", "")))
    return int(match.group(1)) if match else None


def check_state(gh: Gh, repo: str, head: str) -> tuple[bool, list[Mapping[str, Any]], int]:
    body = gh.get(f"/repos/{repo}/commits/{head}/check-runs?per_page=100").body or {}
    runs = run_rows(body)
    pending = any(r.get("status") != "completed" for r in runs)
    return pending, [r for r in runs if r.get("conclusion") in FAILED], len(runs)


def _check_signals(gh: Gh, repo: str, pr: Mapping[str, Any], head: str, at: float, link: str | None) -> list[Signal]:
    if not head:
        return []
    pending, failed, total = check_state(gh, repo, head)
    if pending or not failed:
        return []
    number = int(pr["number"])
    names = ", ".join(safe_text(r.get("name"), 40) for r in failed[:3])
    lines = [f"{len(failed)} of {total} checks failed on {repo}#{number}: {_title(pr)}", f"Failing: {names}"]
    job = next((found for r in failed if (found := job_id(r)) is not None), None)
    if job is not None:
        try:
            lines += summarize_failure(gh.job_log_tail(repo, job))[:3]
        except CollectorError:
            lines.append("The failing job's log could not be read.")
    return [_signal("checks_red", repo, number, head[:8], lines, at, link)]


def subject_path(note: Mapping[str, Any], key: str = "url") -> str | None:
    return api_path(str((note.get("subject") or {}).get(key) or ""))
