from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from gateway.initiative.collectors._support import (
    PASS_BUDGET_SECONDS, CliRunner, CollectorError, CollectorUnavailable, Deadline, cap_signals, proactive_setting, remember,
    run_cli)
from gateway.initiative.collectors.github_client import Gh, gh_env, gh_ready
from gateway.initiative.collectors.github_facts import (
    check_state, epoch, latest_reviews, owner_signals, request_signals, subject_path)
from gateway.initiative.signals import Collected, Signal

_FEED = "/notifications?all=false&per_page=50"
_SUBJECTS = frozenset({"PullRequest", "Issue", "CheckSuite"})
_REASONS = frozenset({"review_requested", "mention", "team_mention", "assign", "author", "comment", "state_change", "ci_activity"})
_ASKS = frozenset({"mention", "team_mention", "assign"})
_WITH_COMMENT = frozenset({"mention", "team_mention", "author", "comment"})
MAX_NOTIFICATIONS = 15
GIVE_UP_AFTER = 3
DEFAULT_POLL_SECONDS = 60


def skipped(repo: str, patterns: object) -> bool:
    listed = {str(p).strip().lower() for p in patterns} if isinstance(patterns, (list, tuple, set)) else set()
    full = repo.lower()
    return full in listed or f"{full.partition('/')[0]}/*" in listed


class GithubCollector:
    name = "github"
    interval_seconds = 180

    def __init__(self, *, runner: CliRunner = run_cli, budget: float = PASS_BUDGET_SECONDS,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._runner = runner
        self._budget = budget
        self._clock = clock

    def available(self, home: Path) -> bool:
        return gh_ready(home)

    def collect(self, home: Path, cursor: Mapping[str, object] | None, now: float) -> Collected:
        gh = self._gh(home)
        if cursor is None:
            return Collected((), self._baseline(gh, now))
        if now < float(cursor.get("not_before", 0)):  # type: ignore[arg-type]
            return Collected((), dict(cursor))
        # an unchanged feed answers 304, which costs no rate limit
        reply = gh.get(_FEED, etag=str(cursor["etag"]) if cursor.get("etag") else None)
        wait = _poll_wait(reply.headers)
        if reply.status == 304:
            return Collected((), {**cursor, "not_before": now + wait})
        skip = proactive_setting(home, "github", "skip_repos", default=())
        since = float(cursor.get("since", 0))  # type: ignore[arg-type]
        due = sorted((n for n in reply.body or () if _relevant(n, since, skip)), key=lambda n: epoch(n.get("updated_at")))
        found, since, failed, complete = self._walk(gh, due, str(cursor.get("login", "")), since, dict(cursor.get("failed", {})))  # type: ignore[call-overload]
        emitted = [str(k) for k in cursor.get("emitted", ())]  # type: ignore[union-attr]
        fresh = [s for s in found if s.key not in emitted]
        signals = cap_signals(fresh, lambda more: Signal(
            key=f"github:more:{fresh[0].key}", source="github", story="github:more", text=f"and {more} more GitHub updates",
            at=now, trusted=True))
        # keep the old etag while notifications are left over, or the next poll would answer 304 and never reach them
        etag = reply.headers.get("etag") if complete else cursor.get("etag")
        return Collected(signals, {
            "login": cursor.get("login"), "etag": etag, "since": since, "not_before": now + wait,
            "failed": failed, "emitted": remember(emitted, (s.key for s in signals))})

    def still_true(self, home: Path, signal: Signal) -> bool:
        parts = signal.key.split(":")
        if len(parts) != 4 or parts[0] != "github" or parts[1] not in _PR_KINDS:
            return True
        repo, _, number = parts[2].partition("#")
        try:
            gh = self._gh(home)
            pr = gh.get(f"/repos/{repo}/pulls/{number}", missing=True)
            return pr.status != 404 and _still(parts[1], gh, repo, pr.body, parts[3])
        except CollectorError:
            return True

    def _gh(self, home: Path) -> Gh:
        return Gh(gh_env(home), Deadline(self._budget, self._clock), self._runner)

    def _baseline(self, gh: Gh, now: float) -> dict[str, object]:
        login = str((gh.get("/user").body or {}).get("login", ""))
        feed = gh.get(_FEED)
        newest = max((epoch(n.get("updated_at")) for n in feed.body or ()), default=now)
        return {"login": login, "etag": feed.headers.get("etag"), "since": newest, "not_before": now + _poll_wait(feed.headers),
                "failed": {}, "emitted": []}

    def _walk(self, gh: Gh, due: list[dict[str, Any]], me: str, since: float, failed: dict[str, int]):
        found: list[Signal] = []
        done = 0
        for note in due[:MAX_NOTIFICATIONS]:
            nid = str(note.get("id"))
            try:
                found += self._signals_for(gh, note, me)
            except CollectorUnavailable:
                if not done:
                    raise
                return found, since, failed, False
            except CollectorError:
                failed[nid] = failed.get(nid, 0) + 1
                if failed[nid] < GIVE_UP_AFTER:
                    return found, since, failed, False
                del failed[nid]
            done += 1
            since = max(since, epoch(note.get("updated_at")))
        return found, since, failed, len(due) <= MAX_NOTIFICATIONS

    def _signals_for(self, gh: Gh, note: Mapping[str, Any], me: str) -> list[Signal]:
        repo = str((note.get("repository") or {}).get("full_name", ""))
        subject = note.get("subject") or {}
        reason = str(note.get("reason", ""))
        path = subject_path(note)
        if not path or not repo:
            return []
        if subject.get("type") == "CheckSuite":
            suite = gh.get(path, missing=True).body or {}
            prs = suite.get("pull_requests") or ()
            if suite.get("conclusion") not in ("failure", "timed_out") or not prs:
                return []
            path = f"/repos/{repo}/pulls/{prs[0]['number']}"
        if subject.get("type") == "Issue" and reason not in _ASKS:
            return []
        item = gh.get(path, missing=True).body
        if not item:
            return []
        comment = self._comment(gh, note) if reason in _WITH_COMMENT else None
        out = request_signals(reason, repo, item, note, comment)
        is_pr = "merged" in item or "head" in item
        if is_pr and (item.get("user") or {}).get("login") == me:
            out += owner_signals(gh, repo, item, note, me, None if out else comment, reason)
        return out

    @staticmethod
    def _comment(gh: Gh, note: Mapping[str, Any]) -> Mapping[str, Any] | None:
        path = subject_path(note, "latest_comment_url")
        return gh.get(path, missing=True).body if path else None


_PR_KINDS = frozenset({"review_requested", "checks_red", "changes_requested", "approved", "merged"})


def _still(kind: str, gh: Gh, repo: str, pr: Mapping[str, Any], disc: str) -> bool:
    head = str((pr.get("head") or {}).get("sha", ""))
    if kind == "merged":
        return True
    if pr.get("state") != "open":
        return False
    if kind in ("checks_red", "approved") and not head.startswith(disc):
        return False
    if kind == "checks_red":
        pending, failed, _ = check_state(gh, repo, head)
        return pending or bool(failed)
    if kind == "changes_requested":
        me = str((gh.get("/user").body or {}).get("login", ""))
        return any(r["state"] == "CHANGES_REQUESTED" for r in latest_reviews(gh, repo, int(pr["number"]), me).values())
    return True


def _relevant(note: Any, since: float, skip: object) -> bool:
    if not isinstance(note, dict) or epoch(note.get("updated_at")) <= since:
        return False
    repo = str((note.get("repository") or {}).get("full_name", ""))
    return ((note.get("subject") or {}).get("type") in _SUBJECTS and note.get("reason") in _REASONS
            and bool(repo) and not skipped(repo, skip))


def _poll_wait(headers: Mapping[str, str]) -> float:
    try:
        return max(float(headers.get("x-poll-interval", DEFAULT_POLL_SECONDS)), 0.0)
    except ValueError:
        return float(DEFAULT_POLL_SECONDS)


COLLECTOR = GithubCollector()
