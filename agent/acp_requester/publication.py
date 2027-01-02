"""Review before publication: the requester approves one exact patch for one exact push target, and
anything that changed since (patch, repository, push URL, push rights, grant) voids the approval."""

from __future__ import annotations

import hashlib
import threading
from dataclasses import dataclass
from typing import Protocol

from agent.acp_requester.consent import ConsentPrompt, ReviewSummary, require_yes
from agent.acp_requester.grants import GrantStore
from agent.acp_requester.models import BridgeDenied, DenyReason, Grant, RepoId


@dataclass(frozen=True)
class ForgeFacts:
    repo_id: str
    canonical: str
    push_url: str
    can_push: bool


class ForgeProbe(Protocol):
    def facts(self, repo: RepoId) -> ForgeFacts: ...


@dataclass(frozen=True)
class DiffStats:
    files_changed: int
    insertions: int
    deletions: int


@dataclass(frozen=True)
class DiffApproval:
    task_id: str
    patch_sha256: str
    base_sha: str
    repo_canonical: str
    push_url: str


@dataclass(frozen=True)
class PublishTicket:
    task_id: str
    patch_sha256: str
    push_url: str
    repo: RepoId


def _sha256(patch: bytes) -> str:
    return hashlib.sha256(patch).hexdigest()


def _host_path(repo: RepoId) -> str:
    return f"{repo.host}/{repo.owner}/{repo.name}"


class PublicationGate:
    def __init__(
        self, probe: ForgeProbe, store: GrantStore, prompt: ConsentPrompt
    ) -> None:
        self._probe = probe
        self._store = store
        self._prompt = prompt
        self._lock = threading.Lock()
        self._approvals: dict[str, DiffApproval] = {}

    def _active_grant(self, grant_id: str) -> Grant:
        grant = self._store.get(grant_id)
        if grant is None:
            raise BridgeDenied(DenyReason.NO_GRANT)
        if not grant.active:
            raise BridgeDenied(DenyReason.REVOKED)
        return grant

    def _current_facts(self, repo: RepoId) -> ForgeFacts:
        facts = self._probe.facts(repo)
        if facts.repo_id != repo.forge_id or facts.canonical != _host_path(repo):
            raise BridgeDenied(DenyReason.REPO_CHANGED)
        return facts

    def request_approval(
        self, task_id: str, grant_id: str, patch: bytes, base_sha: str, stats: DiffStats
    ) -> DiffApproval:
        repo = self._active_grant(grant_id).scope.repo
        facts = self._current_facts(repo)
        if not facts.can_push:
            raise BridgeDenied(DenyReason.NO_PUSH_RIGHTS)
        approval = DiffApproval(
            task_id, _sha256(patch), base_sha, repo.canonical, facts.push_url
        )
        summary = ReviewSummary(
            task_id=task_id,
            patch_sha256=approval.patch_sha256,
            files_changed=stats.files_changed,
            insertions=stats.insertions,
            deletions=stats.deletions,
            repo=repo.canonical,
            push_url=facts.push_url,
        )
        require_yes(
            lambda: self._prompt.confirm_publication(summary),
            DenyReason.CONSENT_DECLINED,
        )
        with self._lock:
            self._approvals[task_id] = approval
        return approval

    def authorize_publish(
        self, task_id: str, grant_id: str, current_patch: bytes
    ) -> PublishTicket:
        repo = self._active_grant(grant_id).scope.repo
        with self._lock:
            approval = self._approvals.get(task_id)
            if approval is None:
                raise BridgeDenied(DenyReason.APPROVAL_MISSING)
            if _sha256(current_patch) != approval.patch_sha256:
                del self._approvals[task_id]
                raise BridgeDenied(DenyReason.APPROVAL_INVALIDATED)
            if approval.repo_canonical != repo.canonical:
                del self._approvals[task_id]
                raise BridgeDenied(DenyReason.REPO_CHANGED)
            facts = self._current_facts(repo)
            if facts.push_url != approval.push_url:
                raise BridgeDenied(DenyReason.PUSH_TARGET_CHANGED)
            if not facts.can_push:
                raise BridgeDenied(DenyReason.NO_PUSH_RIGHTS)
            del self._approvals[task_id]
            return PublishTicket(
                task_id, approval.patch_sha256, approval.push_url, repo
            )
