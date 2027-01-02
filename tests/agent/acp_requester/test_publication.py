"""Failure cases first: revoked or unknown grant, repo id changed, canonical name changed, no push
rights at request and at publish, push URL moved, patch changed (incl. takeover edit, never
revives), approval missing, reviewer declines, ticket reuse."""

from __future__ import annotations

import hashlib

import pytest

from agent.acp_requester.grants import GrantStore
from agent.acp_requester.models import BridgeDenied, DenyReason
from agent.acp_requester.publication import DiffStats, ForgeFacts, PublicationGate
from tests.agent.acp_requester.policy_support import NOW, ScriptedPrompt, make_grant

PATCH = b"diff --git a/x b/x\n+synthetic\n"
STATS = DiffStats(1, 1, 0)
GOOD = ForgeFacts(
    "4242", "github.com/example/widgets", "https://github.com/example/widgets.git", True
)


class Probe:
    def __init__(self, facts: ForgeFacts = GOOD) -> None:
        self.current = facts

    def facts(self, repo):
        return self.current


@pytest.fixture
def env(tmp_path):
    store = GrantStore(tmp_path / "g.json")
    grant = make_grant()
    store.add(grant)
    probe = Probe()
    prompt = ScriptedPrompt()
    return PublicationGate(probe, store, prompt), store, grant, probe, prompt


def reason(fn, *args) -> DenyReason:
    with pytest.raises(BridgeDenied) as caught:
        fn(*args)
    return caught.value.reason


def approve(gate, grant):
    return gate.request_approval("t1", grant.grant_id, PATCH, "abc123", STATS)


def test_approve_then_publish_once(env):
    gate, _, grant, _, prompt = env
    approval = approve(gate, grant)
    summary = prompt.seen[0]
    assert (
        summary.patch_sha256
        == hashlib.sha256(PATCH).hexdigest()
        == approval.patch_sha256
    )
    assert (summary.files_changed, summary.insertions, summary.push_url) == (
        1,
        1,
        GOOD.push_url,
    )
    ticket = gate.authorize_publish("t1", grant.grant_id, PATCH)
    assert (ticket.push_url, ticket.repo) == (GOOD.push_url, grant.scope.repo)
    assert (
        reason(gate.authorize_publish, "t1", grant.grant_id, PATCH)
        is DenyReason.APPROVAL_MISSING
    )


def test_publish_without_approval(env):
    gate, _, grant, _, _ = env
    assert (
        reason(gate.authorize_publish, "t1", grant.grant_id, PATCH)
        is DenyReason.APPROVAL_MISSING
    )


def test_reviewer_declines_or_crashes_stores_nothing(env):
    gate, _, grant, _, prompt = env
    prompt.answer = False
    assert reason(approve, gate, grant) is DenyReason.CONSENT_DECLINED
    prompt.answer, prompt.raises = True, True
    assert reason(approve, gate, grant) is DenyReason.CONSENT_DECLINED
    assert (
        reason(gate.authorize_publish, "t1", grant.grant_id, PATCH)
        is DenyReason.APPROVAL_MISSING
    )


def test_changed_patch_invalidates_and_never_revives(env):
    gate, _, grant, _, _ = env
    approve(gate, grant)
    assert reason(
        gate.authorize_publish, "t1", grant.grant_id, PATCH + b"+takeover\n"
    ) is (DenyReason.APPROVAL_INVALIDATED)
    assert (
        reason(gate.authorize_publish, "t1", grant.grant_id, PATCH)
        is DenyReason.APPROVAL_MISSING
    )


def test_revoked_grant_refuses_approval_and_publication(env):
    gate, store, grant, _, _ = env
    approve(gate, grant)
    store.revoke(grant.grant_id, NOW)
    assert (
        reason(gate.authorize_publish, "t1", grant.grant_id, PATCH)
        is DenyReason.REVOKED
    )
    assert reason(approve, gate, grant) is DenyReason.REVOKED


def test_unknown_grant(env):
    gate, _, _, _, _ = env
    assert (
        reason(gate.request_approval, "t1", "g_none", PATCH, "abc", STATS)
        is DenyReason.NO_GRANT
    )


@pytest.mark.parametrize(
    "facts",
    [
        ForgeFacts("9999", GOOD.canonical, GOOD.push_url, True),
        ForgeFacts("4242", "github.com/example/renamed", GOOD.push_url, True),
    ],
)
def test_repo_changed_at_request_and_at_publish(env, facts):
    gate, _, grant, probe, _ = env
    probe.current = facts
    assert reason(approve, gate, grant) is DenyReason.REPO_CHANGED
    probe.current = GOOD
    approve(gate, grant)
    probe.current = facts
    assert (
        reason(gate.authorize_publish, "t1", grant.grant_id, PATCH)
        is DenyReason.REPO_CHANGED
    )


def test_no_push_rights_at_request_and_at_publish(env):
    gate, _, grant, probe, _ = env
    probe.current = ForgeFacts("4242", GOOD.canonical, GOOD.push_url, False)
    assert reason(approve, gate, grant) is DenyReason.NO_PUSH_RIGHTS
    probe.current = GOOD
    approve(gate, grant)
    probe.current = ForgeFacts("4242", GOOD.canonical, GOOD.push_url, False)
    assert (
        reason(gate.authorize_publish, "t1", grant.grant_id, PATCH)
        is DenyReason.NO_PUSH_RIGHTS
    )


def test_push_target_changed(env):
    gate, _, grant, probe, _ = env
    approve(gate, grant)
    probe.current = ForgeFacts(
        "4242", GOOD.canonical, "https://github.com/evil/fork.git", True
    )
    assert (
        reason(gate.authorize_publish, "t1", grant.grant_id, PATCH)
        is DenyReason.PUSH_TARGET_CHANGED
    )
