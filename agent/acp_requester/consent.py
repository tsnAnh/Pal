"""Requester-local consent: what the person at this machine reads and answers before anything runs,
leaves the machine or is published. Every hook fails closed."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from agent.acp_requester.grants import AuthorizedOffer
from agent.acp_requester.models import BridgeDenied, DenyReason, GrantScope


@dataclass(frozen=True)
class TaskSummary:
    offer_id: str
    title: str
    prompt: str
    agent: str
    repo: str
    base_ref: str
    user_id: str
    workspace_id: str


@dataclass(frozen=True)
class UploadSummary:
    task_id: str
    kind: str
    size: int
    sha256: str


@dataclass(frozen=True)
class ReviewSummary:
    task_id: str
    patch_sha256: str
    files_changed: int
    insertions: int
    deletions: int
    repo: str
    push_url: str


class ConsentPrompt(Protocol):
    def confirm_pairing(self, scope: GrantScope, sas: str) -> bool: ...

    def confirm_task(self, summary: TaskSummary) -> bool: ...

    def confirm_upload(self, summary: UploadSummary) -> bool: ...

    def confirm_publication(self, summary: ReviewSummary) -> bool: ...


@dataclass(frozen=True)
class TaskConsent:
    offer_id: str
    offer_digest: str


def require_yes(answer: Callable[[], bool], reason: DenyReason) -> None:
    try:
        granted = bool(answer())
    except Exception as exc:
        raise BridgeDenied(reason, "prompt failed") from exc
    if not granted:
        raise BridgeDenied(reason, "declined")


def obtain_task_consent(
    prompt: ConsentPrompt, authorized: AuthorizedOffer
) -> TaskConsent:
    offer = authorized.offer
    summary = TaskSummary(
        offer_id=offer.offer_id,
        title=offer.title,
        prompt=offer.prompt,
        agent=offer.agent.value,
        repo=offer.scope.repo.canonical,
        base_ref=offer.base_ref,
        user_id=offer.scope.user_id,
        workspace_id=offer.scope.workspace_id,
    )
    require_yes(lambda: prompt.confirm_task(summary), DenyReason.CONSENT_DECLINED)
    return TaskConsent(offer.offer_id, hashlib.sha256(offer.signed_bytes()).hexdigest())
