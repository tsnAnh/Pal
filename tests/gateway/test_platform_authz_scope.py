"""Platform authorization reads must honor the per-profile secret scope (#93522).

Under ``gateway.multiplex_profiles`` every secondary profile is constructed
inside ``_profile_runtime_scope`` and its ``.env`` lives in that scope —
``gateway/run.py`` explicitly does NOT mutate ``os.environ`` with it. Raw
``os.getenv`` authorization reads therefore (a) silently miss the secondary
profile's own allowlists (fail-closed no-replies) and (b) leak the default
profile's ``GATEWAY_ALLOW_ALL_USERS`` / allowlists into secondary profiles
(fail-open admissions).

Covers the scoped authorization env reader the gateway gates on
(``platform_gate_env``) and the own-policy startup guard built on the scope.
"""

import contextlib
import os
from types import SimpleNamespace

import pytest

from agent.secret_scope import reset_secret_scope, set_secret_scope
from gateway.platforms._shared import platform_gate_env

ALLOWLIST_VARS = ["TELEGRAM_ALLOWED_USERS", "SLACK_ALLOWED_USERS", "DISCORD_ALLOWED_USERS"]


@contextlib.contextmanager
def _scope(secrets):
    token = set_secret_scope(secrets)
    try:
        yield
    finally:
        reset_secret_scope(token)


@pytest.fixture
def multiplex_on(monkeypatch):
    """Simulate a multiplexed deployment: scoped misses fail closed.

    With multiplexing off, a scope miss deliberately falls through to
    os.environ (the cron-overlay contract) — the cross-profile leak only
    exists while the multiplexer is active, which is exactly the #93522
    scenario.
    """
    monkeypatch.setattr("agent.secret_scope._MULTIPLEX_ACTIVE", True)


@pytest.mark.parametrize("var", ALLOWLIST_VARS)
def test_gate_env_reads_profile_scope_first(var, multiplex_on, monkeypatch):
    """Scope value wins over anything in os.environ."""
    monkeypatch.setenv(var, "FROM-DEFAULT-ENV")

    with _scope({var: "from-profile-scope"}):
        assert platform_gate_env(var, "") == "from-profile-scope"


@pytest.mark.parametrize("var", ALLOWLIST_VARS)
def test_gate_env_does_not_leak_default_env_into_scoped_miss(var, multiplex_on, monkeypatch):
    """Scoped miss must return the default, NOT fall through to os.environ.

    This is the fail-closed half of #93522: the default profile's
    ``*`` allowlist in process env must not answer a secondary profile's gate.
    """
    monkeypatch.setenv(var, "*")
    monkeypatch.setenv("GATEWAY_ALLOW_ALL_USERS", "true")

    with _scope({}):
        assert platform_gate_env(var, "restricted-default") == "restricted-default"
        assert platform_gate_env("GATEWAY_ALLOW_ALL_USERS", "") == ""


@pytest.mark.parametrize("var", ALLOWLIST_VARS)
def test_gate_env_falls_back_to_environ_without_scope(var, monkeypatch):
    """Single-profile (no scope installed): os.environ remains authoritative."""
    monkeypatch.setenv(var, "legacy-env-value")
    assert platform_gate_env(var, "") == "legacy-env-value"


def test_startup_guard_uses_scoped_gateway_flag(multiplex_on, monkeypatch):
    """_own_policy_open_startup_violation must consult the scope for
    GATEWAY_ALLOW_ALL_USERS, not raw os.environ (#93522)."""
    from gateway.config import Platform
    from gateway.platform_registry import platform_registry
    from gateway.run import _own_policy_open_startup_violation

    real_get = platform_registry.get
    own_policy_entry = SimpleNamespace(
        own_policy_env=("PHOTON_DM_POLICY", "PHOTON_GROUP_POLICY"),
        allow_all_env="PHOTON_ALLOW_ALL_USERS",
    )
    monkeypatch.setattr(platform_registry, "get",
                        lambda key: own_policy_entry if key == "photon" else real_get(key))

    class _PlatformConfig:
        enabled = True
        extra = {"dm_policy": "open"}

    class _Config:
        platforms = {Platform("photon"): _PlatformConfig()}

    cfg = _Config()
    with _scope({"GATEWAY_ALLOW_ALL_USERS": "true"}):
        assert _own_policy_open_startup_violation(cfg) is None

    with _scope({}):
        monkeypatch.setitem(os.environ, "GATEWAY_ALLOW_ALL_USERS", "true")
        reason = _own_policy_open_startup_violation(cfg)
        assert reason is not None and "photon" in reason.lower()
