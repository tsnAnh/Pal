"""The gateway warns a profile's home channels before its Nous Portal sign-in runs out (#135518)."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from gateway.config import Platform
from gateway.nous_grant_notice import send_nous_grant_notices
from tests.fakes.providers.oauth_jwt import make_jwt


def _sign_in(home, approved_days_ago: float | None = None, *, horizon_days: float | None = None) -> None:
    now = datetime.now(UTC)
    state = {
        "portal_base_url": "http://127.0.0.1:9", "client_id": "hermes-cli", "scope": "inference:invoke",
        "access_token": make_jwt("t", ttl_s=6 * 3600), "refresh_token": "rt",
        "obtained_at": now.isoformat(), "expires_at": (now + timedelta(hours=6)).isoformat(),
    }
    if approved_days_ago is not None:
        state["grant_obtained_at"] = (now - timedelta(days=approved_days_ago)).isoformat()
    if horizon_days is not None:
        state["refresh_expires_at"] = (now + timedelta(days=horizon_days)).isoformat()
    (home / "auth.json").write_text(json.dumps({"version": 1, "providers": {"nous": state}}), encoding="utf-8")


class _Runner:
    """Just the surface the notice reads: served homes and the home-channel send."""

    def __init__(self, home) -> None:
        self._served_profile_homes = {"default": home}
        self._primary_profile_name = "default"
        self.sent: list[str] = []
        self._home = SimpleNamespace(chat_id="999", thread_id=None)

    def _served_home_channel_transports(self):
        yield None, Platform.TELEGRAM, SimpleNamespace(), self._home, object()

    async def _send_home_channel_message(self, platform, home, transport, message, failure_fmt) -> bool:
        self.sent.append(message)
        return True


def test_an_expiring_grant_never_warns_a_non_pal_home_channel(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    runner = _Runner(tmp_path)

    _sign_in(tmp_path, approved_days_ago=5)
    asyncio.run(send_nous_grant_notices(runner))
    assert runner.sent == []  # a healthy grant is silent

    _sign_in(tmp_path, approved_days_ago=28)
    asyncio.run(send_nous_grant_notices(runner))
    asyncio.run(send_nous_grant_notices(runner))  # the hourly re-check, or a restart, the same day
    assert runner.sent == []  # a home channel is never Pal delivery, so the warning is dropped


def test_a_near_portal_horizon_never_warns_a_non_pal_home_channel(tmp_path, monkeypatch) -> None:
    """A Portal horizon that slid past the fixed estimate keeps the gateway silent, a sign-in
    from before approval times were recorded is still due once its reported horizon is near,
    and a sign-in nearing the Portal's one-year cap is due from a week out; no home channel hears either."""
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    runner = _Runner(tmp_path)

    _sign_in(tmp_path, approved_days_ago=28, horizon_days=30)  # day 28, but the Portal slid it
    asyncio.run(send_nous_grant_notices(runner))
    assert runner.sent == []

    _sign_in(tmp_path, horizon_days=2)  # no recorded approval time
    asyncio.run(send_nous_grant_notices(runner))
    asyncio.run(send_nous_grant_notices(runner))
    assert runner.sent == []

    _sign_in(tmp_path, approved_days_ago=358.5, horizon_days=6.5)
    asyncio.run(send_nous_grant_notices(runner))
    assert runner.sent == []
