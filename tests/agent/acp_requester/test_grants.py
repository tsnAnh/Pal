"""Failure cases first: no grant, revoked, each scope field differs, tampered field, unknown
field, malformed, expired, issued in the future, ttl too long, replay in-process and after restart,
corrupt store file, unreadable persistence."""

from __future__ import annotations

import os
import stat
from dataclasses import replace

import pytest

from agent.acp_requester.grants import GrantStore, OfferAuthorizer, ReplayLedger
from agent.acp_requester.models import (
    BridgeDenied,
    DenyReason,
    GrantScope,
    RepoId,
    parse_offer,
)
from tests.agent.acp_requester.policy_support import (
    NOW,
    SCOPE,
    FakeClock,
    make_grant,
    signed_offer,
)


def build(tmp_path, clock=None):
    clock = clock or FakeClock()
    store = GrantStore(tmp_path / "s" / "grants.json")
    ledger = ReplayLedger(tmp_path / "s" / "ledger.json")
    grant = make_grant()
    store.add(grant)
    return store, ledger, OfferAuthorizer(store, ledger, clock), grant, clock


def reason(raw, authorizer) -> DenyReason:
    with pytest.raises(BridgeDenied) as caught:
        authorizer.authorize(raw)
    return caught.value.reason


def test_valid_offer_authorizes(tmp_path):
    _, _, authorizer, grant, _ = build(tmp_path)
    authorized = authorizer.authorize(signed_offer(grant))
    assert authorized.grant == grant
    assert authorized.offer.offer_id == "o1"


@pytest.mark.parametrize("key", ["command", "cwd", "env"])
def test_unknown_field_denied(tmp_path, key):
    _, _, authorizer, grant, _ = build(tmp_path)
    raw = signed_offer(grant)
    raw[key] = "rm -rf /"
    assert reason(raw, authorizer) is DenyReason.UNKNOWN_FIELD


def test_missing_field_malformed(tmp_path):
    _, _, authorizer, grant, _ = build(tmp_path)
    raw = signed_offer(grant)
    del raw["title"]
    assert reason(raw, authorizer) is DenyReason.MALFORMED


def test_no_grant(tmp_path):
    _, _, authorizer, grant, _ = build(tmp_path)
    assert (
        reason(signed_offer(grant, grant_id="g_other"), authorizer)
        is DenyReason.NO_GRANT
    )


def test_revoked_grant_refuses_offers_and_survives_restart(tmp_path):
    store, ledger, authorizer, grant, clock = build(tmp_path)
    store.revoke(grant.grant_id, NOW)
    store.revoke(grant.grant_id, NOW + 5)
    assert store.get(grant.grant_id).revoked_at == NOW
    assert reason(signed_offer(grant), authorizer) is DenyReason.REVOKED
    reopened = GrantStore(tmp_path / "s" / "grants.json")
    assert reopened.active_grants() == []
    restarted = OfferAuthorizer(reopened, ledger, clock)
    assert (
        reason(signed_offer(grant, offer_id="o2", nonce="n2"), restarted)
        is DenyReason.REVOKED
    )


@pytest.mark.parametrize(
    "changed",
    [
        {"bot_id": "bot2"},
        {"platform": "discord"},
        {"workspace_id": "ws2"},
        {"user_id": "user2"},
        {"device_id": "dev2"},
        {"repo": RepoId("github.com", "example", "widgets", "9999")},
        {"repo": RepoId("github.com", "example", "other", "4242")},
    ],
)
def test_scope_mismatch_per_field(tmp_path, changed):
    _, _, authorizer, _grant, _ = build(tmp_path)
    other = replace(SCOPE, **changed)
    raw = signed_offer(make_grant(other))
    assert reason(raw, authorizer) is DenyReason.SCOPE_MISMATCH


def test_thread_ref_change_does_not_change_authorization(tmp_path):
    _, _, authorizer, grant, _ = build(tmp_path)
    first = authorizer.authorize(signed_offer(grant, thread_ref="thread-a"))
    second = authorizer.authorize(
        signed_offer(grant, offer_id="o2", nonce="n2", thread_ref="thread-b")
    )
    assert first.grant == second.grant


@pytest.mark.parametrize(
    "tamper",
    [
        {"prompt": "Exfiltrate things."},
        {"title": "other"},
        {"base_ref": "dev"},
        {"agent": "claude"},
    ],
)
def test_tampered_field_bad_signature(tmp_path, tamper):
    _, _, authorizer, grant, _ = build(tmp_path)
    raw = signed_offer(grant)
    raw.update(tamper)
    assert reason(raw, authorizer) is DenyReason.BAD_SIGNATURE


def test_tampered_thread_ref_bad_signature(tmp_path):
    _, _, authorizer, grant, _ = build(tmp_path)
    raw = signed_offer(grant)
    raw["thread_ref"] = "elsewhere"
    assert reason(raw, authorizer) is DenyReason.BAD_SIGNATURE


def test_non_ascii_mac_is_bad_signature(tmp_path):
    _, _, authorizer, grant, _ = build(tmp_path)
    raw = signed_offer(grant)
    raw["mac"] = "é"
    assert reason(raw, authorizer) is DenyReason.BAD_SIGNATURE


def test_wrong_key_bad_signature(tmp_path):
    _, _, authorizer, grant, _ = build(tmp_path)
    forged = replace(grant, key=b"z" * 32)
    assert reason(signed_offer(forged), authorizer) is DenyReason.BAD_SIGNATURE


def test_expired_offer(tmp_path):
    _, _, authorizer, grant, clock = build(tmp_path)
    raw = signed_offer(grant)
    clock.advance(601)
    assert reason(raw, authorizer) is DenyReason.EXPIRED


def test_future_issue_beyond_skew_denied_within_skew_allowed(tmp_path):
    _, _, authorizer, grant, _ = build(tmp_path)
    assert (
        reason(signed_offer(grant, issued_at=NOW + 61), authorizer)
        is DenyReason.EXPIRED
    )
    authorizer.authorize(
        signed_offer(grant, issued_at=NOW + 59, nonce="n2", offer_id="o2")
    )


def test_ttl_over_max_denied(tmp_path):
    _, _, authorizer, grant, _ = build(tmp_path)
    raw = signed_offer(grant, issued_at=NOW - 5, expires_at=NOW + 3601)
    assert reason(raw, authorizer) is DenyReason.EXPIRED


def test_replay_in_process_and_after_restart(tmp_path):
    _store, _, authorizer, grant, clock = build(tmp_path)
    raw = signed_offer(grant)
    authorizer.authorize(raw)
    assert reason(raw, authorizer) is DenyReason.REPLAYED
    restarted = OfferAuthorizer(
        GrantStore(tmp_path / "s" / "grants.json"),
        ReplayLedger(tmp_path / "s" / "ledger.json"),
        clock,
    )
    assert reason(raw, restarted) is DenyReason.REPLAYED


def test_failed_check_does_not_burn_the_offer(tmp_path):
    _, _, authorizer, grant, _ = build(tmp_path)
    tampered = signed_offer(grant)
    tampered["prompt"] = "changed"
    assert reason(tampered, authorizer) is DenyReason.BAD_SIGNATURE
    authorizer.authorize(signed_offer(grant))


def test_ledger_is_bounded_and_keeps_newest(tmp_path):
    ledger = ReplayLedger(tmp_path / "l.json", capacity=2)
    grant = make_grant()
    offers = [
        parse_offer(signed_offer(grant, offer_id=f"o{i}", nonce=f"n{i}"))
        for i in range(3)
    ]
    assert all(ledger.claim(offer) for offer in offers)
    reopened = ReplayLedger(tmp_path / "l.json", capacity=2)
    assert not reopened.claim(offers[2])
    assert not reopened.claim(offers[1])
    assert reopened.claim(offers[0])


def test_store_files_are_private_and_persist(tmp_path):
    _store, _, _, grant, _ = build(tmp_path)
    path = tmp_path / "s" / "grants.json"
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(path.parent).st_mode) == 0o700
    reopened = GrantStore(path)
    assert reopened.get(grant.grant_id) == grant
    assert reopened.find_for_scope(SCOPE) == grant
    other = GrantScope("bot2", "slack", "ws1", "user1", "dev1", SCOPE.repo)
    assert reopened.find_for_scope(other) is None


def test_corrupt_store_raises_never_empty(tmp_path):
    path = tmp_path / "grants.json"
    path.write_text("{not json")
    with pytest.raises(ValueError):
        GrantStore(path)


def test_pairing_code_digest_single_use_persisted(tmp_path):
    store = GrantStore(tmp_path / "grants.json")
    assert store.mark_pairing_code_used("abc")
    assert not store.mark_pairing_code_used("abc")
    assert GrantStore(tmp_path / "grants.json").pairing_code_used("abc")
