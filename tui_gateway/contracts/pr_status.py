from __future__ import annotations

from .base import Payload, Result, WireEnum
from .common import ProfileParams
from .registry import event, method


class PullRequestAccess(WireEnum):
    granted = "granted"
    revoked = "revoked"


class PullRequestState(WireEnum):
    open = "open"
    draft = "draft"
    merged = "merged"
    closed = "closed"


class CheckAccess(WireEnum):
    granted = "granted"
    denied = "denied"


class CheckResult(WireEnum):
    passed = "passed"
    failed = "failed"
    running = "running"
    skipped = "skipped"
    neutral = "neutral"
    unknown = "unknown"


class CheckRun(Result):
    run_id: str
    name: str
    step: str | None = None
    result: CheckResult
    log_ref: str | None = None


class CheckSet(Result):
    repo: str
    head_sha: str
    access: CheckAccess
    complete: bool
    runs: list[CheckRun]


class PullRequestItem(Result):
    url: str
    access: PullRequestAccess
    repo: str | None = None
    number: int | None = None
    title: str | None = None
    state: PullRequestState | None = None
    author: str | None = None
    head_branch: str | None = None
    base_branch: str | None = None
    additions: int | None = None
    deletions: int | None = None
    changed_files: int | None = None
    merged_at: str | None = None
    closed_at: str | None = None
    checks: CheckSet | None = None


class PrStatusListParams(ProfileParams):
    session_id: str


class PrStatusListResult(Result):
    items: list[PullRequestItem]
    fetched_at: str | None = None
    live: bool


class PrStatusChangedPayload(Payload):
    profile: str
    session_id: str


method("pr.status.list", params=PrStatusListParams, result=PrStatusListResult,
       doc="Pull requests this chat's bot mentioned, newest first, read with the bot's own GitHub login. "
           "live means pr.status.changed follows for this chat. Answers 4180 when GitHub is not connected.")
event("pr.status.changed", PrStatusChangedPayload,
      doc="A chat's pull request list changed: a new link, or a pull request or check moved. Call pr.status.list again.")
