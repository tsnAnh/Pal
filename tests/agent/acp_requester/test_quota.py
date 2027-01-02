from __future__ import annotations

import pytest

from agent.acp_requester.quota import (
    CompletionAssessment,
    OwnerCap,
    QuotaDecision,
    assess_from_plan,
    decide_on_quota,
    is_quota_error,
)


def plan(*statuses):
    return [{"content": "step", "status": status} for status in statuses]


def test_assess_from_plan_counts_completed():
    assessment = assess_from_plan(
        plan("completed", "in_progress", "pending", "completed"), 8.0
    )
    assert assessment == CompletionAssessment(0.5, 8.0)
    assert assess_from_plan([], 3.0) == CompletionAssessment(None, 3.0)


@pytest.mark.parametrize(
    ("progress", "spent", "cap", "expected"),
    [
        (0.5, 10.0, OwnerCap(10.0), QuotaDecision.CONTINUE),
        (0.5, 10.0, OwnerCap(9.99), QuotaDecision.WAIT),
        (0.8, 8.0, OwnerCap(2.0), QuotaDecision.CONTINUE),
        (1.0, 8.0, OwnerCap(0.0), QuotaDecision.CONTINUE),
        (0.1, 1.0, OwnerCap(5.0), QuotaDecision.WAIT),
        (0.5, 10.0, None, QuotaDecision.WAIT),
        (None, 10.0, OwnerCap(1000.0), QuotaDecision.WAIT),
        (0.0, 10.0, OwnerCap(1000.0), QuotaDecision.WAIT),
    ],
)
def test_decision_table(progress, spent, cap, expected):
    assert decide_on_quota(CompletionAssessment(progress, spent), cap) is expected


@pytest.mark.parametrize(
    ("code", "message", "data", "expected"),
    [
        (-32000, "x", {"kind": "quota"}, True),
        (-32000, "x", {"quota": True}, True),
        (-32029, "x", None, True),
        (-32000, "Rate Limit reached", None, True),
        (-32000, "Monthly QUOTA exhausted", None, True),
        (-32000, "usage limit hit", None, True),
        (-32000, "internal error", {"kind": "other"}, False),
        (-32000, "internal error", "quota", False),
        (-32603, "", None, False),
    ],
)
def test_is_quota_error(code, message, data, expected):
    assert is_quota_error(code, message, data) is expected
