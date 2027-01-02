"""The shapes every other module of the requester bridge shares; no I/O, no behaviour beyond parsing.

Identity (``GrantScope``) is what a grant binds: bot, platform, workspace or guild, user, device and
canonical repository. Where a task was asked (``TaskOffer.thread_ref``) is routing only and is never
part of a scope, a signature's subject match or a grant lookup.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

MAX_PROMPT_CHARS = 20_000
MAX_TITLE_CHARS = 200
MAX_THREAD_REF_CHARS = 256
_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:@-]{0,127}\Z")
_SEPARATORS = re.compile("[\\x00\\x1e\\x1f]")
_BRANCH = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,199}\Z")
_HOST = re.compile(r"[a-z0-9][a-z0-9.-]{0,252}\Z")
_SEGMENT = re.compile(r"[a-z0-9][a-z0-9._-]{0,99}\Z")


class AgentKind(str, Enum):
    OPENCODE = "opencode"
    CODEX = "codex"
    CLAUDE = "claude"


class DenyReason(str, Enum):
    UNKNOWN_FIELD = "unknown_field"
    MALFORMED = "malformed"
    BAD_SIGNATURE = "bad_signature"
    NO_GRANT = "no_grant"
    REVOKED = "revoked"
    SCOPE_MISMATCH = "scope_mismatch"
    EXPIRED = "expired"
    REPLAYED = "replayed"
    CONSENT_DECLINED = "consent_declined"
    UNSUPPORTED_PLATFORM = "unsupported_platform"
    UNSUPPORTED_PERMISSION = "unsupported_permission"
    UNSUPPORTED_PROTOCOL = "unsupported_protocol"
    UNSUPPORTED_AGENT = "unsupported_agent"
    OFFLINE = "offline"
    REPO_CHANGED = "repo_changed"
    PUSH_TARGET_CHANGED = "push_target_changed"
    NO_PUSH_RIGHTS = "no_push_rights"
    APPROVAL_MISSING = "approval_missing"
    APPROVAL_INVALIDATED = "approval_invalidated"
    UPLOAD_NOT_CONSENTED = "upload_not_consented"
    PATH_OUTSIDE_WORKSPACE = "path_outside_workspace"
    PAIRING_FAILED = "pairing_failed"


class BridgeDenied(Exception):
    """A request the bridge refuses. ``reason`` is a stable code; the message never carries secrets."""

    def __init__(self, reason: DenyReason, detail: str = "") -> None:
        super().__init__(f"{reason.value}: {detail}" if detail else reason.value)
        self.reason = reason
        self.detail = detail


@dataclass(frozen=True)
class RepoId:
    """Canonical repository: lowercased ``host/owner/name`` plus the forge's stable numeric id, so a
    rename, transfer or re-created repo under the same name is not the same repository."""

    host: str
    owner: str
    name: str
    forge_id: str

    def __post_init__(self) -> None:
        if not (
            _HOST.match(self.host)
            and _SEGMENT.match(self.owner)
            and _SEGMENT.match(self.name)
            and _TOKEN.match(self.forge_id)
        ):
            raise BridgeDenied(DenyReason.MALFORMED, "repository identity")

    @property
    def canonical(self) -> str:
        return f"{self.host}/{self.owner}/{self.name}#{self.forge_id}"


def parse_repo(url: str, forge_id: str) -> RepoId:
    """Canonicalize ``https://host/owner/name(.git)`` or ``git@host:owner/name(.git)``; refuse
    embedded credentials, ports, extra path parts, queries and every other scheme."""
    match = re.fullmatch(
        r"https://([^/@:?#]+)/([^/@:?#]+)/([^/@:?#]+?)(?:\.git)?/?", url.strip()
    ) or re.fullmatch(
        r"git@([^/@:?#]+):([^/@:?#]+)/([^/@:?#]+?)(?:\.git)?", url.strip()
    )
    if match is None:
        raise BridgeDenied(DenyReason.MALFORMED, "repository url")
    host, owner, name = (part.lower() for part in match.groups())
    return RepoId(host, owner, name, forge_id)


@dataclass(frozen=True)
class GrantScope:
    bot_id: str
    platform: str
    workspace_id: str
    user_id: str
    device_id: str
    repo: RepoId

    def __post_init__(self) -> None:
        for value in (
            self.bot_id,
            self.platform,
            self.workspace_id,
            self.user_id,
            self.device_id,
        ):
            if not _TOKEN.match(value):
                raise BridgeDenied(DenyReason.MALFORMED, "scope field")

    def canonical(self) -> bytes:
        parts = (
            self.bot_id,
            self.platform,
            self.workspace_id,
            self.user_id,
            self.device_id,
            self.repo.canonical,
        )
        return "\x1f".join(parts).encode()


@dataclass(frozen=True)
class Grant:
    grant_id: str
    scope: GrantScope
    key: bytes = field(repr=False)
    created_at: float
    revoked_at: float | None = None

    @property
    def active(self) -> bool:
        return self.revoked_at is None


_OFFER_KEYS = frozenset(
    {
        "offer_id",
        "grant_id",
        "scope",
        "thread_ref",
        "title",
        "prompt",
        "base_ref",
        "agent",
        "issued_at",
        "expires_at",
        "nonce",
        "mac",
    }
)
_SCOPE_KEYS = frozenset(
    {
        "bot_id",
        "platform",
        "workspace_id",
        "user_id",
        "device_id",
        "repo_url",
        "repo_id",
    }
)


@dataclass(frozen=True)
class TaskOffer:
    """What the hub may send: text and identifiers only. Shell commands, paths, environment and
    credentials have no field, and an unknown key is a denial, not an ignore."""

    offer_id: str
    grant_id: str
    scope: GrantScope
    thread_ref: str
    title: str
    prompt: str
    base_ref: str
    agent: AgentKind
    issued_at: float
    expires_at: float
    nonce: str
    mac: str

    def signed_bytes(self) -> bytes:
        parts = (
            self.offer_id,
            self.grant_id,
            self.scope.canonical().decode(),
            self.thread_ref,
            self.title,
            self.prompt,
            self.base_ref,
            self.agent.value,
            repr(self.issued_at),
            repr(self.expires_at),
            self.nonce,
        )
        return "\x1e".join(parts).encode()


def parse_offer(raw: Mapping[str, Any]) -> TaskOffer:
    if not isinstance(raw, Mapping) or set(raw) - _OFFER_KEYS or _OFFER_KEYS - set(raw):
        unknown = sorted(set(raw) - _OFFER_KEYS) if isinstance(raw, Mapping) else []
        raise BridgeDenied(
            DenyReason.UNKNOWN_FIELD if unknown else DenyReason.MALFORMED,
            ",".join(unknown),
        )
    scope_raw = raw["scope"]
    if not isinstance(scope_raw, Mapping) or set(scope_raw) != _SCOPE_KEYS:
        raise BridgeDenied(DenyReason.MALFORMED, "scope")
    try:
        scope = GrantScope(
            bot_id=_text(scope_raw["bot_id"]),
            platform=_text(scope_raw["platform"]),
            workspace_id=_text(scope_raw["workspace_id"]),
            user_id=_text(scope_raw["user_id"]),
            device_id=_text(scope_raw["device_id"]),
            repo=parse_repo(_text(scope_raw["repo_url"]), _text(scope_raw["repo_id"])),
        )
        agent = AgentKind(_text(raw["agent"]))
        issued_at, expires_at = float(raw["issued_at"]), float(raw["expires_at"])
    except (ValueError, TypeError) as exc:
        raise BridgeDenied(DenyReason.MALFORMED, "offer field") from exc
    if not (math.isfinite(issued_at) and math.isfinite(expires_at)):
        raise BridgeDenied(DenyReason.MALFORMED, "offer time")
    base_ref = _text(raw["base_ref"])
    prompt, title, thread_ref = (
        _text(raw["prompt"]),
        _text(raw["title"]),
        _text(raw["thread_ref"]),
    )
    if (
        not _BRANCH.match(base_ref)
        or ".." in base_ref
        or base_ref.endswith(("/", ".lock"))
        or not prompt
        or len(prompt) > MAX_PROMPT_CHARS
        or len(title) > MAX_TITLE_CHARS
        or len(thread_ref) > MAX_THREAD_REF_CHARS
        or any(_SEPARATORS.search(text) for text in (prompt, title, thread_ref))
    ):
        raise BridgeDenied(DenyReason.MALFORMED, "offer text")
    for token in (raw["offer_id"], raw["grant_id"], raw["nonce"]):
        if not _TOKEN.match(_text(token)):
            raise BridgeDenied(DenyReason.MALFORMED, "offer id")
    return TaskOffer(
        offer_id=raw["offer_id"],
        grant_id=raw["grant_id"],
        scope=scope,
        thread_ref=thread_ref,
        title=title,
        prompt=prompt,
        base_ref=base_ref,
        agent=agent,
        issued_at=issued_at,
        expires_at=expires_at,
        nonce=raw["nonce"],
        mac=_text(raw["mac"]),
    )


def _text(value: Any) -> str:
    if not isinstance(value, str):
        raise BridgeDenied(DenyReason.MALFORMED, "field type")
    return value


class TaskState(str, Enum):
    OFFERED = "offered"
    AWAITING_CONSENT = "awaiting_consent"
    RUNNING = "running"
    PAUSED = "paused"
    READY_FOR_REVIEW = "ready_for_review"
    APPROVED = "approved"
    PUBLISHED = "published"
    CANCELLED = "cancelled"
    DENIED = "denied"
    REVOKED = "revoked"
    FAILED = "failed"


class PauseReason(str, Enum):
    QUOTA = "quota"
    OFFLINE = "offline"
    UNSUPPORTED = "unsupported"


TERMINAL_STATES = frozenset(
    {
        TaskState.PUBLISHED,
        TaskState.CANCELLED,
        TaskState.DENIED,
        TaskState.REVOKED,
        TaskState.FAILED,
    }
)
TRANSITIONS: Mapping[TaskState, frozenset[TaskState]] = {
    TaskState.OFFERED: frozenset({TaskState.AWAITING_CONSENT, TaskState.DENIED}),
    TaskState.AWAITING_CONSENT: frozenset(
        {TaskState.RUNNING, TaskState.DENIED, TaskState.CANCELLED}
    ),
    TaskState.RUNNING: frozenset(
        {
            TaskState.PAUSED,
            TaskState.READY_FOR_REVIEW,
            TaskState.CANCELLED,
            TaskState.REVOKED,
            TaskState.FAILED,
        }
    ),
    TaskState.PAUSED: frozenset(
        {TaskState.RUNNING, TaskState.CANCELLED, TaskState.REVOKED, TaskState.FAILED}
    ),
    TaskState.READY_FOR_REVIEW: frozenset(
        {
            TaskState.APPROVED,
            TaskState.RUNNING,
            TaskState.CANCELLED,
            TaskState.REVOKED,
            TaskState.FAILED,
        }
    ),
    TaskState.APPROVED: frozenset(
        {
            TaskState.PUBLISHED,
            TaskState.READY_FOR_REVIEW,
            TaskState.RUNNING,
            TaskState.CANCELLED,
            TaskState.REVOKED,
            TaskState.FAILED,
        }
    ),
}


class EventKind(str, Enum):
    """Outbound events carry state and counters, never file content, prompts or diffs."""

    TASK_STARTED = "task_started"
    STATE_CHANGED = "state_changed"
    CHECKPOINT_SAVED = "checkpoint_saved"
    DIFF_READY = "diff_ready"
    QUOTA_PAUSED = "quota_paused"
    DENIED = "denied"
    FAILED = "failed"


@dataclass(frozen=True)
class Event:
    task_id: str
    seq: int
    kind: EventKind
    data: Mapping[str, str | int | float | bool] = field(default_factory=dict)
