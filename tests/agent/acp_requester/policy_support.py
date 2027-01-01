from __future__ import annotations

from dataclasses import dataclass, field

from agent.acp_requester.consent import (
    ReviewSummary,
    TaskSummary,
    UploadSummary,
)
from agent.acp_requester.grants import sign_offer
from agent.acp_requester.models import (
    Grant,
    GrantScope,
    RepoId,
    parse_offer,
)

REPO = RepoId("github.com", "example", "widgets", "4242")
SCOPE = GrantScope("bot1", "slack", "ws1", "user1", "dev1", REPO)
NOW = 1_000_000.0


class FakeClock:
    def __init__(self, now: float = NOW) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@dataclass
class ScriptedPrompt:
    answer: bool = True
    raises: bool = False
    seen: list[object] = field(default_factory=list)

    def _respond(self, summary: object) -> bool:
        self.seen.append(summary)
        if self.raises:
            raise RuntimeError("ui crashed")
        return self.answer

    def confirm_pairing(self, scope: GrantScope, sas: str) -> bool:
        return self._respond((scope, sas))

    def confirm_task(self, summary: TaskSummary) -> bool:
        return self._respond(summary)

    def confirm_upload(self, summary: UploadSummary) -> bool:
        return self._respond(summary)

    def confirm_publication(self, summary: ReviewSummary) -> bool:
        return self._respond(summary)


def make_grant(scope: GrantScope = SCOPE, grant_id: str = "g_test") -> Grant:
    return Grant(grant_id, scope, b"k" * 32, NOW - 10)


def offer_fields(grant: Grant, **overrides: object) -> dict[str, object]:
    fields: dict[str, object] = {
        "offer_id": "o1",
        "grant_id": grant.grant_id,
        "scope": {
            "bot_id": grant.scope.bot_id,
            "platform": grant.scope.platform,
            "workspace_id": grant.scope.workspace_id,
            "user_id": grant.scope.user_id,
            "device_id": grant.scope.device_id,
            "repo_url": f"https://{grant.scope.repo.host}/{grant.scope.repo.owner}/{grant.scope.repo.name}",
            "repo_id": grant.scope.repo.forge_id,
        },
        "thread_ref": "thread-a",
        "title": "Fix it",
        "prompt": "Please fix the widget.",
        "base_ref": "main",
        "agent": "codex",
        "issued_at": NOW - 5,
        "expires_at": NOW + 600,
        "nonce": "n1",
        "mac": "",
    }
    fields.update(overrides)
    return fields


def signed_offer(grant: Grant, **overrides: object) -> dict[str, object]:
    raw = offer_fields(grant, **overrides)
    offer = parse_offer(raw)
    raw["mac"] = sign_offer(grant, offer)
    return raw
