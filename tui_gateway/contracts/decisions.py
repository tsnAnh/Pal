from __future__ import annotations

from .base import Result, WireEnum
from .common import ProfileParams
from .registry import method


class DecisionScope(WireEnum):
    bot = "bot"
    project = "project"
    global_ = "global"


class DecisionStatus(WireEnum):
    active = "active"
    superseded = "superseded"


class OwnerDecision(Result):
    id: str
    text: str
    topic: str
    scope: DecisionScope
    source: str
    said_at: float
    supersedes: str | None = None
    status: DecisionStatus


class DecisionsListParams(ProfileParams):
    pass


class DecisionsListResult(Result):
    decisions: list[OwnerDecision]


method("decisions.list", params=DecisionsListParams, result=DecisionsListResult,
       doc="The owner decisions this profile's bot saved, newest first, superseded ones included.")


class DecisionsRevokeParams(ProfileParams):
    id: str


class DecisionsRevokeResult(Result):
    ok: bool


method("decisions.revoke", params=DecisionsRevokeParams, result=DecisionsRevokeResult,
       doc="Delete one saved decision, so the bot asks again. No verb creates or edits a decision.")
