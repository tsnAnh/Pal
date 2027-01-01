"""Decide whether a quota-paused task may keep going from owner-authorised spend, using only the
progress the agent itself reported through its ACP plan."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import Enum
from typing import Any

QUOTA_ERROR_CODES = frozenset({-32029})
_QUOTA_PHRASES = ("rate limit", "quota", "usage limit")


@dataclass(frozen=True)
class OwnerCap:
    units: float


@dataclass(frozen=True)
class CompletionAssessment:
    progress: float | None
    spent_units: float


class QuotaDecision(str, Enum):
    CONTINUE = "continue"
    WAIT = "wait"


def assess_from_plan(
    entries: Sequence[Mapping[str, Any]], spent_units: float
) -> CompletionAssessment:
    if not entries:
        return CompletionAssessment(None, spent_units)
    done = sum(1 for entry in entries if entry.get("status") == "completed")
    return CompletionAssessment(done / len(entries), spent_units)


def decide_on_quota(
    assessment: CompletionAssessment, cap: OwnerCap | None
) -> QuotaDecision:
    progress = assessment.progress
    if cap is None or progress is None or progress <= 0:
        return QuotaDecision.WAIT
    projected_remaining = assessment.spent_units * (1 - progress) / progress
    if projected_remaining <= cap.units:
        return QuotaDecision.CONTINUE
    return QuotaDecision.WAIT


def is_quota_error(code: int, message: str, data: Any) -> bool:
    if isinstance(data, Mapping) and (
        data.get("kind") == "quota" or data.get("quota") is True
    ):
        return True
    if code in QUOTA_ERROR_CODES:
        return True
    lowered = message.lower()
    return any(phrase in lowered for phrase in _QUOTA_PHRASES)
