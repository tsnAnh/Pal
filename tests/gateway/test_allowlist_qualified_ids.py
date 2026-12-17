"""Allowlist matching compares qualified user_ids, not bare '@' localparts.

A bare allowlist entry ``alice`` must not admit ``alice@<any domain>`` on a
platform whose user_id is '@'-shaped — domains the sender controls.
"""

import pytest

from gateway.config import Platform
from gateway.session import SessionSource


def _source(platform: Platform, user_id: str) -> SessionSource:
    return SessionSource(
        platform=platform,
        user_id=user_id,
        chat_id=user_id,
        user_name="tester",
        chat_type="dm",
    )


def _make_runner():
    from gateway.run import GatewayRunner

    runner = object.__new__(GatewayRunner)
    runner.pairing_store = None
    return runner


@pytest.mark.parametrize(
    ("platform", "env_var"),
    [(Platform.SLACK, "SLACK_ALLOWED_USERS"), (Platform.TELEGRAM, "GATEWAY_ALLOWED_USERS")],
)
def test_bare_localpart_entry_admits_no_foreign_domain(monkeypatch, platform, env_var):
    for key in ("TELEGRAM_ALLOWED_USERS", "TELEGRAM_ALLOW_ALL_USERS"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv(env_var, "alice,bob@corp.example")
    runner = _make_runner()

    assert runner._is_user_authorized(_source(platform, "alice@evil.example")) is False
    assert runner._is_user_authorized(_source(platform, "bob@evil.example")) is False
    assert runner._is_user_authorized(_source(platform, "bob@corp.example")) is True
