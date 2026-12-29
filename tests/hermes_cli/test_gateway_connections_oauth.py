"""Token upkeep for an oauth-mode saved gateway and the proxy's reach hook.

Contracts: an expired access token is rotated through the remote's refresh route and a 401 there
drops the sign-in; ``resolve_target`` sends exactly Desktop's credentials per auth mode. The remote
here is an HTTP stand-in.
"""
from __future__ import annotations

import hashlib
import json
import time

import httpx
import pytest

from hermes_cli import gateway_connections as store
from hermes_cli import gateway_connections_oauth as oauth
from hermes_cli import gateway_connections_reach as reach

REMOTE = "https://remote.example:8443/hermes"


class FakeRemote:
    """The remote's /api/status, /auth/native/refresh and /api/auth/ws-ticket."""

    def __init__(self):
        self.refresh_status = 200
        self.calls: list[tuple[str, dict]] = []
        self.serial = 0
        self.login_header: str | None = None  # a v1.1.0 remote has the login id only in the body, an older one nowhere
        self.login_body: str | None = None

    def _tokens(self, expires_in: int) -> httpx.Response:
        self.serial += 1
        body = {"access_token": f"at-{self.serial}", "refresh_token": f"rt-{self.serial}",
                "token_type": "Bearer", "expires_at": int(time.time()) + expires_in,
                "provider": "basic", "user_id": "u1"}
        if self.login_body is not None:
            body["login_id"] = self.login_body
        named = {} if self.login_header is None else {"x-hermes-login-id": self.login_header}
        return httpx.Response(200, json=body, headers=named)

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/hermes")
        body = json.loads(request.content or b"{}")
        self.calls.append((path, {**dict(request.headers), **body}))
        if path == "/api/status":
            return httpx.Response(200, json={"auth_flows": ["cookie", "native_pkce"]})
        if path == "/auth/native/refresh":
            if self.refresh_status != 200:
                return httpx.Response(self.refresh_status, json={"error": "session_expired"})
            return self._tokens(3600)
        if path == "/api/auth/ws-ticket":
            return httpx.Response(200, json={"ticket": "tk-1"})
        return httpx.Response(404)


@pytest.fixture
def remote(monkeypatch, tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(root))
    fake = FakeRemote()
    monkeypatch.setattr(oauth, "_client", lambda: httpx.Client(transport=httpx.MockTransport(fake.handle)))
    return fake


def _save(**fields) -> str:
    connection, _registry = store.save_connection({"kind": "remote", "label": fields.pop("label", "Remote"),
                                                   "url": REMOTE, **fields})
    return connection["id"]


def _sign_in(remote: FakeRemote, connection_id: str) -> None:
    store.write_tokens(connection_id, oauth.parse_token_response(remote._tokens(3600)), issued_by=REMOTE)


def test_shared_legacy_renewals_keep_desktops_original_login_key(remote):
    cid = _save(authMode="oauth")
    _sign_in(remote, cid)
    renewed = store.read_tokens(cid)
    assert renewed
    expected = hashlib.sha256(renewed["accessToken"].encode()).hexdigest()
    for _ in range(2):
        previous = renewed["accessToken"]
        reach.resolve_target(cid, rejected_token=previous)
        renewed = store.read_tokens(cid)
        assert renewed and renewed["accessToken"] != previous
        assert renewed.get("legacyKey") == expected
        assert "loginId" not in renewed


@pytest.mark.parametrize("named, kept", [(None, "native:a"), ("native:b", "native:b")])
def test_a_renewal_keeps_the_login_id_unless_the_reply_names_another(remote, named, kept):
    """A proxy can drop the header; the renewed login is still the one Desktop shares and signs out of."""
    remote.login_header = "native:a"
    cid = _save(authMode="oauth")
    _sign_in(remote, cid)
    remote.login_header = named
    for _ in range(2):
        previous = store.read_tokens(cid)["accessToken"]
        reach.resolve_target(cid, rejected_token=previous)
        renewed = store.read_tokens(cid)
        assert renewed["accessToken"] != previous
        assert (renewed.get("loginId"), renewed.get("legacyKey")) == (kept, None)


def test_a_sign_in_during_a_renewal_keeps_its_own_login_id(remote, monkeypatch):
    remote.login_header = "native:a"
    cid = _save(authMode="oauth")
    _sign_in(remote, cid)
    old = store.read_tokens(cid)
    newer = {**old, "accessToken": "at-newer", "loginId": "native:b"}
    post = oauth._post_json

    def signed_in_again_meanwhile(*args):
        remote.login_header = None
        reply = post(*args)
        store.write_tokens(cid, newer)
        return reply

    monkeypatch.setattr(oauth, "_post_json", signed_in_again_meanwhile)
    assert oauth.ensure_access_token(cid, rejected_token=old["accessToken"]).access_token == "at-newer"
    assert store.read_tokens(cid)["loginId"] == "native:b"


@pytest.mark.parametrize("header, body, kept", [
    ("native:h", None, "native:h"), (None, "native:b", "native:b"), (None, None, None),
    ("native:h", "native:b", "native:h"), ("", "native:b", "native:b")])
def test_sign_in_and_renewal_each_keep_the_login_id_the_remote_names(remote, header, body, kept):
    remote.login_header, remote.login_body = header, body
    cid = _save(authMode="oauth")
    _sign_in(remote, cid)
    signed_in = store.read_tokens(cid)
    reach.resolve_target(cid, rejected_token=signed_in["accessToken"])
    renewed = store.read_tokens(cid)
    assert renewed["accessToken"] != signed_in["accessToken"]
    assert (signed_in.get("loginId"), renewed.get("loginId")) == (kept, kept)


def test_an_expiring_access_token_is_rotated_and_a_rejected_refresh_drops_the_sign_in(remote):
    cid = _save(authMode="oauth")
    _sign_in(remote, cid)
    assert reach.resolve_target(cid) == (REMOTE, {"Authorization": "Bearer at-1"})

    stored = store.read_tokens(cid)
    store.write_tokens(cid, {**stored, "expiresAt": int(time.time()) + 10})
    assert reach.resolve_target(cid)[1]["Authorization"] == "Bearer at-2"
    assert store.read_tokens(cid)["refreshToken"] == "rt-2"
    # The remote answered 401 to the current token: one forced rotation.
    assert reach.resolve_target(cid, rejected_token="at-2")[1]["Authorization"] == "Bearer at-3"

    remote.refresh_status = 503
    with pytest.raises(oauth.OAuthSignInError):
        reach.resolve_target(cid, rejected_token="at-3")
    assert store.read_tokens(cid)["accessToken"] == "at-3"  # kept through an outage
    remote.refresh_status = 401
    with pytest.raises(oauth.NotSignedIn):
        reach.resolve_target(cid, rejected_token="at-3")
    assert store.read_tokens(cid) is None


def test_token_mode_sends_the_session_token_header_and_the_entry_headers(remote):
    cid = _save(token="secret-token", headers={"CF-Access-Client-Secret": "cf-secret"})
    assert reach.resolve_target(cid) == (
        REMOTE, {"CF-Access-Client-Secret": "cf-secret", "X-Hermes-Session-Token": "secret-token"})
    assert reach.mint_ws_ticket(cid) is None
    with pytest.raises(store.ConnectionStoreError):
        reach.resolve_target("local")


def test_an_oauth_socket_ticket_is_minted_with_the_bearer(remote, monkeypatch):
    cid = _save(authMode="oauth")
    _sign_in(remote, cid)
    monkeypatch.setattr(reach, "_post_ticket", lambda base, headers: oauth._client().post(
        f"{base}/api/auth/ws-ticket", headers=headers))
    assert reach.mint_ws_ticket(cid) == "tk-1"
    ticket_call = next(h for p, h in remote.calls if p == "/api/auth/ws-ticket")
    assert ticket_call["authorization"] == "Bearer at-1"


