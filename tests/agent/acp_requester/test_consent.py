"""Failure cases first: prompt says no, prompt raises, consent never cached across offers."""

from __future__ import annotations

import hashlib

import pytest

from agent.acp_requester.consent import obtain_task_consent
from agent.acp_requester.grants import AuthorizedOffer
from agent.acp_requester.models import BridgeDenied, DenyReason, parse_offer
from tests.agent.acp_requester.policy_support import (
    ScriptedPrompt,
    make_grant,
    signed_offer,
)


def authorized(**overrides) -> AuthorizedOffer:
    grant = make_grant()
    return AuthorizedOffer(parse_offer(signed_offer(grant, **overrides)), grant)


def test_yes_returns_consent_bound_to_offer_digest():
    prompt = ScriptedPrompt()
    offer = authorized()
    consent = obtain_task_consent(prompt, offer)
    assert consent.offer_id == "o1"
    assert (
        consent.offer_digest == hashlib.sha256(offer.offer.signed_bytes()).hexdigest()
    )
    summary = prompt.seen[0]
    assert (summary.prompt, summary.repo, summary.user_id, summary.workspace_id) == (
        "Please fix the widget.",
        "github.com/example/widgets#4242",
        "user1",
        "ws1",
    )


@pytest.mark.parametrize(
    "prompt", [ScriptedPrompt(answer=False), ScriptedPrompt(raises=True)]
)
def test_decline_or_crash_fails_closed(prompt):
    with pytest.raises(BridgeDenied) as caught:
        obtain_task_consent(prompt, authorized())
    assert caught.value.reason is DenyReason.CONSENT_DECLINED


def test_every_offer_asks_again():
    prompt = ScriptedPrompt()
    obtain_task_consent(prompt, authorized())
    obtain_task_consent(prompt, authorized(offer_id="o2", nonce="n2"))
    assert len(prompt.seen) == 2
