from __future__ import annotations

import os
import secrets
import stat
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from hermes_cli import web_server
from hermes_cli.config import read_user_config_raw
from hermes_cli.dashboard_auth import clear_providers, register_provider
from hermes_cli.dashboard_auth.cookies import SESSION_AT_COOKIE, SESSION_RT_COOKIE
from hermes_cli.dashboard_auth.routes import _PW_RATE_MAX_ATTEMPTS, _reset_password_rate_limit
from plugins.dashboard_auth import basic

OLD = "old-password-123"
NEW = "a-brand-new-passphrase"
_ENV = ("HERMES_DASHBOARD_BASIC_AUTH_USERNAME", "HERMES_DASHBOARD_BASIC_AUTH_PASSWORD",
        "HERMES_DASHBOARD_BASIC_AUTH_PASSWORD_HASH", "HERMES_DASHBOARD_BASIC_AUTH_SECRET",
        "HERMES_DASHBOARD_BASIC_AUTH_TTL_SECONDS")


@pytest.fixture
def config_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in _ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    path = tmp_path / "config.yaml"
    path.write_text(
        "# operator notes stay\n"
        "model:\n  default: some-model\n"
        "dashboard:\n  basic_auth:\n    username: admin\n"
        f"    password: {OLD}\n    secret: {secrets.token_hex(32)}\n",
        encoding="utf-8")
    os.chmod(path, 0o600)
    return path


def _provider() -> basic.BasicAuthProvider:
    return basic.BasicAuthProvider(**basic._settings())


@pytest.fixture
def gated(config_path: Path):
    clear_providers()
    provider = _provider()
    register_provider(provider)
    _reset_password_rate_limit()
    state = web_server.app.state
    prev = (getattr(state, "bound_host", None), getattr(state, "bound_port", None),
            getattr(state, "auth_required", None))
    state.bound_host, state.bound_port, state.auth_required = "fly-app.fly.dev", 443, True
    yield TestClient(web_server.app, base_url="https://fly-app.fly.dev"), provider
    clear_providers()
    _reset_password_rate_limit()
    state.bound_host, state.bound_port, state.auth_required = prev


def _login(client: TestClient, password: str):
    return client.post("/auth/password-login",
                       json={"provider": "basic", "username": "admin", "password": password})


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _change(client: TestClient, current: str, new: str, **kw):
    return client.post("/api/auth/password", json={"current_password": current, "new_password": new}, **kw)


def test_wrong_current_password_is_403_and_changes_nothing(gated, config_path):
    client, provider = gated
    session = provider.complete_password_login(username="admin", password=OLD)
    before = config_path.read_bytes()

    resp = _change(client, "not-the-password", NEW, headers=_bearer(session.access_token))

    assert resp.status_code == 403
    assert resp.json()["error"] == "invalid_current_password"
    assert config_path.read_bytes() == before
    assert _login(TestClient(web_server.app, base_url="https://fly-app.fly.dev"), OLD).status_code == 200
    assert provider.verify_session(access_token=session.access_token) is not None


@pytest.mark.parametrize("new", ["short-pw", OLD, "ADMIN", "x" * 1025],
                         ids=["too-short", "same-as-current", "username", "too-long"])
def test_rejected_new_password_is_400_and_changes_nothing(gated, config_path, new):
    client, provider = gated
    session = provider.complete_password_login(username="admin", password=OLD)
    before = config_path.read_bytes()

    resp = _change(client, OLD, new, headers=_bearer(session.access_token))

    assert resp.status_code == 400
    body = resp.json()
    assert body["error"] == "weak_password" and body["detail"]
    assert config_path.read_bytes() == before


def test_bearer_change_returns_new_tokens_and_ends_old_sessions(gated, config_path):
    client, provider = gated
    old = provider.complete_password_login(username="admin", password=OLD)

    resp = _change(client, OLD, NEW, headers=_bearer(old.access_token))

    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True and body["token_type"] == "Bearer" and body["user_id"] == "admin"
    assert "set-cookie" not in {k.lower() for k in resp.headers}
    assert client.get("/api/auth/me", headers=_bearer(body["access_token"])).status_code == 200
    assert client.get("/api/auth/me", headers=_bearer(old.access_token)).status_code == 401
    assert provider.verify_session(access_token=old.access_token) is None

    text = config_path.read_text(encoding="utf-8")
    section = read_user_config_raw(config_path)["dashboard"]["basic_auth"]
    assert "password" not in section
    assert section["password_hash"].startswith("scrypt$")
    assert NEW not in text and OLD not in text
    assert "# operator notes stay" in text
    assert stat.S_IMODE(config_path.stat().st_mode) & 0o077 == 0

    fresh = TestClient(web_server.app, base_url="https://fly-app.fly.dev")
    assert _login(fresh, OLD).status_code == 401
    assert _login(fresh, NEW).status_code == 200


def test_cookie_change_sets_new_cookies_without_tokens_in_body(gated):
    client, _ = gated
    assert _login(client, OLD).status_code == 200
    old_at = client.cookies.get(SESSION_AT_COOKIE) or client.cookies.get(f"__Host-{SESSION_AT_COOKIE}")

    resp = _change(client, OLD, NEW)

    assert resp.status_code == 200
    assert resp.json() == {"ok": True}
    set_cookie = resp.headers.get("set-cookie", "")
    assert SESSION_AT_COOKIE in set_cookie and SESSION_RT_COOKIE in set_cookie
    me = client.get("/api/auth/me")
    assert me.status_code == 200 and me.json()["user_id"] == "admin"
    assert client.get("/api/auth/me", headers=_bearer(old_at)).status_code == 401


def test_cookie_change_during_a_transparent_refresh_keeps_the_new_cookies(gated):
    client, provider = gated
    old = provider.complete_password_login(username="admin", password=OLD)

    resp = _change(client, OLD, NEW, headers={"Cookie": f"__Host-{SESSION_RT_COOKIE}={old.refresh_token}"})

    assert resp.status_code == 200
    jar = {c.name: c.value for c in resp.cookies.jar}
    at = jar.get(f"__Host-{SESSION_AT_COOKIE}") or jar.get(SESSION_AT_COOKIE)
    rt = jar.get(f"__Host-{SESSION_RT_COOKIE}") or jar.get(SESSION_RT_COOKIE)
    assert provider.verify_session(access_token=at) is not None
    assert provider.refresh_session(refresh_token=rt).user_id == "admin"


def test_environment_managed_password_is_409_and_changes_nothing(gated, config_path, monkeypatch):
    client, _ = gated
    monkeypatch.setenv("HERMES_DASHBOARD_BASIC_AUTH_PASSWORD", OLD)
    clear_providers()
    provider = _provider()
    register_provider(provider)
    session = provider.complete_password_login(username="admin", password=OLD)
    before = config_path.read_bytes()

    resp = _change(client, OLD, NEW, headers=_bearer(session.access_token))

    assert resp.status_code == 409
    assert resp.json()["error"] == "not_supported"
    assert config_path.read_bytes() == before
    providers = {p["name"]: p for p in client.get("/api/auth/providers").json()["providers"]}
    assert providers["basic"]["supports_password_change"] is True


def test_another_process_over_the_same_config_follows_the_change(gated):
    client, provider = gated
    other = _provider()
    old = other.complete_password_login(username="admin", password=OLD)
    assert other.verify_session(access_token=old.access_token) is not None

    resp = _change(client, OLD, NEW, headers=_bearer(provider.complete_password_login(
        username="admin", password=OLD).access_token))
    assert resp.status_code == 200

    assert other.verify_session(access_token=old.access_token) is None
    with pytest.raises(basic.InvalidCredentialsError):
        other.complete_password_login(username="admin", password=OLD)
    assert other.verify_session(
        access_token=other.complete_password_login(username="admin", password=NEW).access_token) is not None


def test_no_session_is_401_and_repeated_attempts_are_429(gated, config_path):
    client, provider = gated
    assert _change(client, OLD, NEW).status_code == 401

    session = provider.complete_password_login(username="admin", password=OLD)
    before = config_path.read_bytes()
    codes = [_change(client, "wrong-current-pw", NEW, headers=_bearer(session.access_token)).status_code
             for _ in range(_PW_RATE_MAX_ATTEMPTS + 1)]
    assert codes[:-1] == [403] * _PW_RATE_MAX_ATTEMPTS
    assert codes[-1] == 429
    limited = _change(client, OLD, NEW, headers=_bearer(session.access_token))
    assert limited.status_code == 429 and limited.json()["error"] == "rate_limited"
    assert config_path.read_bytes() == before
