"""Failure cases first: hub without hello, wrong code on the hub end, forged hub MAC, local decline,
prompt crash, only one end confirmed, expired session, code reuse (same store and after reopen)."""

from __future__ import annotations

import pytest

from agent.acp_requester.grants import GrantStore
from agent.acp_requester.models import BridgeDenied, DenyReason
from agent.acp_requester.pairing import (
    PairingSession,
    derive_sas,
    hub_confirmation_mac,
    new_pairing_code,
)
from tests.agent.acp_requester.policy_support import SCOPE, FakeClock, ScriptedPrompt

HUB_NONCE = "ab" * 16


def open_session(code, clock=None):
    session = PairingSession(SCOPE, code, clock or FakeClock())
    session.receive_hub_hello(HUB_NONCE)
    return session


def denied(fn, *args) -> DenyReason:
    with pytest.raises(BridgeDenied) as caught:
        fn(*args)
    return caught.value.reason


def test_both_ends_confirm_and_grant_is_stored(tmp_path):
    code = new_pairing_code()
    store = GrantStore(tmp_path / "g.json")
    session = open_session(code)
    prompt = ScriptedPrompt()
    session.confirm_locally(prompt)
    assert prompt.seen[0] == (
        SCOPE,
        derive_sas(code, SCOPE, session.device_nonce, HUB_NONCE),
    )
    assert len(session.sas()) == 6 and session.sas().isdigit()
    session.accept_hub_confirmation(
        hub_confirmation_mac(code, SCOPE, session.device_nonce, HUB_NONCE)
    )
    grant = session.finish(store)
    assert grant.grant_id.startswith("g_") and len(grant.key) == 32
    assert GrantStore(tmp_path / "g.json").find_for_scope(SCOPE) == grant


def test_sas_needs_hello():
    session = PairingSession(SCOPE, "code", FakeClock())
    assert denied(session.sas) is DenyReason.PAIRING_FAILED


def test_hub_with_wrong_code_gets_other_sas_and_rejected_mac():
    session = open_session("right-code")
    assert (
        derive_sas("wrong-code", SCOPE, session.device_nonce, HUB_NONCE)
        != session.sas()
    )
    forged = hub_confirmation_mac("wrong-code", SCOPE, session.device_nonce, HUB_NONCE)
    assert denied(session.accept_hub_confirmation, forged) is DenyReason.PAIRING_FAILED


def test_hub_mac_for_other_scope_or_nonce_rejected():
    session = open_session("code")
    other_nonce = hub_confirmation_mac("code", SCOPE, session.device_nonce, "cd" * 16)
    assert (
        denied(session.accept_hub_confirmation, other_nonce)
        is DenyReason.PAIRING_FAILED
    )
    assert denied(session.accept_hub_confirmation, "é") is DenyReason.PAIRING_FAILED


@pytest.mark.parametrize(
    "prompt", [ScriptedPrompt(answer=False), ScriptedPrompt(raises=True)]
)
def test_local_decline_or_crash_fails(prompt):
    assert (
        denied(open_session("code").confirm_locally, prompt)
        is DenyReason.PAIRING_FAILED
    )


def test_finish_needs_both_confirmations(tmp_path):
    store = GrantStore(tmp_path / "g.json")
    local_only = open_session("code")
    local_only.confirm_locally(ScriptedPrompt())
    assert denied(local_only.finish, store) is DenyReason.PAIRING_FAILED
    hub_only = open_session("code")
    hub_only.accept_hub_confirmation(
        hub_confirmation_mac("code", SCOPE, hub_only.device_nonce, HUB_NONCE)
    )
    assert denied(hub_only.finish, store) is DenyReason.PAIRING_FAILED
    assert store.active_grants() == []
    assert not store.pairing_code_used("anything")


def test_expired_session_refuses_each_step(tmp_path):
    clock = FakeClock()
    session = open_session("code", clock)
    session.confirm_locally(ScriptedPrompt())
    session.accept_hub_confirmation(
        hub_confirmation_mac("code", SCOPE, session.device_nonce, HUB_NONCE)
    )
    clock.advance(301)
    assert (
        denied(session.finish, GrantStore(tmp_path / "g.json"))
        is DenyReason.PAIRING_FAILED
    )
    assert (
        denied(session.confirm_locally, ScriptedPrompt()) is DenyReason.PAIRING_FAILED
    )


def finish_pairing(code, store):
    session = open_session(code)
    session.confirm_locally(ScriptedPrompt())
    session.accept_hub_confirmation(
        hub_confirmation_mac(code, SCOPE, session.device_nonce, HUB_NONCE)
    )
    return session.finish(store)


def test_code_is_single_use_even_after_reopen(tmp_path):
    store = GrantStore(tmp_path / "g.json")
    finish_pairing("code", store)
    with pytest.raises(BridgeDenied) as caught:
        finish_pairing("code", store)
    assert caught.value.reason is DenyReason.PAIRING_FAILED
    with pytest.raises(BridgeDenied):
        finish_pairing("code", GrantStore(tmp_path / "g.json"))
    assert len(GrantStore(tmp_path / "g.json").active_grants()) == 1


def test_second_hello_refused():
    session = open_session("code")
    assert denied(session.receive_hub_hello, "ef" * 16) is DenyReason.PAIRING_FAILED
