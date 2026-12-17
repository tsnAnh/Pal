"""Regression tests for own-policy open startup gate in gateway/run.py."""

import pytest

from gateway.config import GatewayConfig, Platform, PlatformConfig
from gateway.run import GatewayRunner

_NAME = "policyprobe"


@pytest.fixture
def own_policy_platform(monkeypatch):
    from gateway.platform_registry import PlatformEntry, platform_registry

    for var in ("POLICYPROBE_DM_POLICY", "POLICYPROBE_GROUP_POLICY", "POLICYPROBE_ALLOW_ALL_USERS"):
        monkeypatch.delenv(var, raising=False)
    platform_registry.register(PlatformEntry(
        name=_NAME, label="Policy Probe", adapter_factory=lambda cfg: None, check_fn=lambda: True,
        allow_all_env="POLICYPROBE_ALLOW_ALL_USERS",
        own_policy_env=("POLICYPROBE_DM_POLICY", "POLICYPROBE_GROUP_POLICY"),
    ))
    yield Platform(_NAME)
    platform_registry.unregister(_NAME)


@pytest.mark.asyncio
async def test_unrelated_allow_all_does_not_bypass_own_policy_open_gate(
    monkeypatch, tmp_path, own_policy_platform,
):
    """TELEGRAM_ALLOW_ALL_USERS must not satisfy another platform's open-policy opt-in."""
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    monkeypatch.delenv("GATEWAY_ALLOW_ALL_USERS", raising=False)
    monkeypatch.setenv("TELEGRAM_ALLOW_ALL_USERS", "true")

    config = GatewayConfig(
        platforms={
            own_policy_platform: PlatformConfig(
                enabled=True,
                extra={"dm_policy": "open"},
            ),
        },
        sessions_dir=tmp_path / "sessions",
    )
    runner = GatewayRunner(config)

    ok = await runner.start()

    assert ok is True
    assert runner.should_exit_cleanly is True
    assert _NAME in (runner.exit_reason or "").lower()
