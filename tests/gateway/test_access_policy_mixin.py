"""Every own-policy adapter must reach the same allow/deny verdict for the same policy inputs.

The predicates used to be hand-copied per-adapter bodies (weixin, qqbot, ...) that
drifted on blank principals and scoped env reads; ``OwnAccessPolicyMixin`` is the single rule.
"""

from __future__ import annotations

import contextlib
import itertools

import pytest

from agent.secret_scope import reset_secret_scope, set_secret_scope
from gateway.platforms.access_policy_mixin import OwnAccessPolicyMixin

POLICIES = ("open", "allowlist", "disabled", "pairing", "typo")
SENDERS = ("alice", "stranger", "", "   ", None)


@contextlib.contextmanager
def _scope(secrets):
    token = set_secret_scope(secrets)
    try:
        yield
    finally:
        reset_secret_scope(token)


class _DemoHost(OwnAccessPolicyMixin):
    ALLOW_ALL_ENV_PREFIX = "DEMO"


def _hosts():
    return {"demo": _DemoHost()}


def _verdicts(host, name, dm_policy, group_policy):
    host._dm_policy, host._group_policy = dm_policy, group_policy
    host._allow_from, host._group_allow_from = ["alice"], ["room-1"]
    out = {}
    for sender in SENDERS:
        out[("dm", sender)] = host._is_dm_allowed(sender or "")
        out[("intake", sender)] = host._is_dm_intake_allowed(sender)
    for group in ("room-1", "room-2"):
        args = (group,)
        out[("group", group)] = host._is_group_allowed(*args)
    return out


# Per-host opt-in var (the one ``hermes gateway setup`` writes). Setting only GATEWAY_ALLOW_ALL_USERS
# would pass with a host whose prefix is missing — that is exactly how an adapter regressed once.
PLATFORM_OPT_IN = {"demo": "DEMO_ALLOW_ALL_USERS"}


def _all_agree(hosts, opt_in_for, label):
    for dm_policy, group_policy in itertools.product(POLICIES, POLICIES):
        table = {}
        for name, host in hosts.items():
            with _scope(opt_in_for(name)):
                table[name] = _verdicts(host, name, dm_policy, group_policy)
        for name, verdicts in table.items():
            assert verdicts == table["demo"], (name, dm_policy, group_policy, label)
        expected_open = bool(opt_in_for("demo")) and dm_policy == "open"
        assert table["demo"][("dm", "stranger")] is expected_open
        assert table["demo"][("intake", "   ")] is False  # blank principal never admitted
        assert table["demo"][("intake", "stranger")] is (dm_policy == "pairing" or expected_open)


@pytest.mark.parametrize("mode", ["none", "gateway", "platform"])
def test_all_own_policy_adapters_agree(monkeypatch, mode):
    for var in ("GATEWAY_ALLOW_ALL_USERS", *PLATFORM_OPT_IN.values()):
        monkeypatch.delenv(var, raising=False)
    opt_in_for = {
        "none": lambda name: {},
        "gateway": lambda name: {"GATEWAY_ALLOW_ALL_USERS": "true"},
        "platform": lambda name: {PLATFORM_OPT_IN[name]: "true"},
    }[mode]
    _all_agree(_hosts(), opt_in_for, mode)


def test_mixin_host_without_prefix_is_rejected_at_class_creation():
    with pytest.raises(TypeError, match="ALLOW_ALL_ENV_PREFIX"):
        class Host(OwnAccessPolicyMixin):
            _dm_policy = "open"


def test_platform_prefix_env_name_is_scoped_and_fail_closed(monkeypatch):
    class Host(OwnAccessPolicyMixin):
        ALLOW_ALL_ENV_PREFIX = "DEMO"
        _dm_policy, _group_policy, _allow_from, _group_allow_from = "open", "open", [], []

    monkeypatch.setattr("agent.secret_scope._MULTIPLEX_ACTIVE", True)
    monkeypatch.setenv("DEMO_ALLOW_ALL_USERS", "true")  # the DEFAULT profile's opt-in
    assert Host()._allow_all_env_names() == ("GATEWAY_ALLOW_ALL_USERS", "DEMO_ALLOW_ALL_USERS")
    with _scope({}):  # secondary profile: scope installed, key absent
        assert Host()._is_dm_allowed("anyone") is False
    with _scope({"DEMO_ALLOW_ALL_USERS": "yes"}):
        assert Host()._is_dm_allowed("anyone") is True
