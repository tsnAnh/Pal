"""Behaviour contracts for Cloud account state."""

from __future__ import annotations

from hermes_cli.cloud_agents.state import MachinePass


def test_machine_pass_repr_hides_the_bearer_token():
    secret = "live-agent-bearer-pass-12345"
    assert secret not in repr(MachinePass(token=secret, expires_at=1234.0, scope="agent:connect"))
