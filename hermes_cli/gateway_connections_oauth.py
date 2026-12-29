"""Token upkeep for an oauth-mode saved gateway.

Native Desktop signs in to an oauth-mode remote/cloud entry with its own PKCE pair and a loopback
listener and stores the result in the store's token file (:func:`gateway_connections.write_tokens`),
keyed by the connection id, as a ``NativeTokenSet``. :func:`ensure_access_token` refreshes those
tokens through the remote's ``/auth/native/refresh`` (single flight per connection, as
``electron/native-access-token.ts``): a 401 there drops the sign-in, anything else keeps it.
"""

from __future__ import annotations

import hashlib
import threading
import time
from dataclasses import dataclass
from typing import Optional
from urllib.parse import urlparse

import httpx

from hermes_cli import gateway_connections as store

#: Refresh this early (``native-oauth.ts::tokenNeedsRefresh``, the server's cookie floor).
REFRESH_SKEW_S = 60
_HTTP_TIMEOUT_S = 15.0


class OAuthSignInError(RuntimeError):
    """A sign-in could not be used or refreshed (the message is safe to show)."""


class NotSignedIn(PermissionError):
    """The oauth-mode connection has no usable sign-in: the user must sign in again."""


_refresh_locks: dict[str, threading.Lock] = {}
_refresh_locks_guard = threading.Lock()


# ── Pure helpers (ports of electron/native-oauth.ts) ─────────────────────────


def _endpoint(base_url: str, path: str) -> str:
    parsed = urlparse(base_url)
    return f"{parsed.scheme}://{parsed.netloc}{parsed.path.rstrip('/')}{path}"


def parse_token_response(response: httpx.Response) -> dict:
    """A remote ``/auth/native/token|refresh`` answer as a ``NativeTokenSet``. The login id is in a
    header; a v1.1.0 remote has it only in the body, an older one nowhere."""
    body = response.json()
    body = body if isinstance(body, dict) else {}
    access = str(body.get("access_token") or "")
    if not access:
        raise OAuthSignInError("The gateway's token response has no access token.")
    try:
        expires_at = float(body.get("expires_at"))
    except (TypeError, ValueError):
        expires_at = 0
    login = response.headers.get("X-Hermes-Login-Id") or body.get("login_id")
    return {"accessToken": access, "refreshToken": str(body.get("refresh_token") or ""),
            **({"loginId": login} if login else {}),
            "expiresAt": int(expires_at), "provider": str(body.get("provider") or ""),
            "userId": str(body.get("user_id") or "")}


def token_needs_refresh(tokens: dict, now: Optional[float] = None) -> bool:
    expires_at = tokens.get("expiresAt") if isinstance(tokens, dict) else None
    if not isinstance(expires_at, (int, float)) or expires_at <= 0:
        return True  # unknown expiry: validate before use
    return (time.time() if now is None else now) >= expires_at - REFRESH_SKEW_S


# ── Remote calls ─────────────────────────────────────────────────────────────


def _client() -> httpx.Client:
    # No proxy settings from the environment and no redirects: the remote's answer is read as is.
    return httpx.Client(timeout=_HTTP_TIMEOUT_S, trust_env=False, follow_redirects=False)


def _post_json(url: str, body: dict, headers: dict) -> httpx.Response:
    with _client() as client:
        return client.post(url, json=body, headers=headers)


# ── Access tokens (electron/native-access-token.ts) ──────────────────────────


def _refresh_lock(connection_id: str) -> threading.Lock:
    with _refresh_locks_guard:
        return _refresh_locks.setdefault(connection_id, threading.Lock())


@dataclass(frozen=True)
class Grant:
    """An access token with the gateway that issued it and the extra headers read with it: the
    caller sends this token to ``base_url`` only."""
    access_token: str
    base_url: str
    headers: dict


def _snapshot(connection_id: str) -> dict:
    snap = store.dial_snapshot(connection_id)
    entry = snap["entry"]
    if entry.get("kind") not in ("remote", "cloud") or entry.get("authMode") != "oauth" or not snap["url"]:
        raise store.ConnectionStoreError(f'"{entry.get("label")}" does not sign in with OAuth.')
    return snap


def ensure_access_token(connection_id: str, *, rejected_token: str = "") -> Grant:
    """A usable access token for *connection_id*, refreshed when at/near expiry, or when
    *rejected_token* (the one the remote just answered 401 to) is still the stored one.

    The token, its issuer URL and the headers come from one store read, so a re-point landing
    meanwhile never pairs one gateway's address with another's sign-in.

    Raises :class:`NotSignedIn` when there is no sign-in or the remote rejects its refresh token
    (the sign-in is dropped), :class:`OAuthSignInError` when the remote cannot be reached (kept)."""
    with _refresh_lock(connection_id):
        snap = _snapshot(connection_id)
        tokens = snap["tokens"]
        if not tokens:
            raise NotSignedIn("Sign in to this gateway first.")
        forced = bool(rejected_token) and rejected_token == tokens.get("accessToken")
        if not forced and not token_needs_refresh(tokens):
            return _grant(tokens, snap["headers"])
        if not tokens.get("refreshToken"):
            store.write_tokens(connection_id, None)
            raise NotSignedIn("The sign-in expired; sign in again.")
        return _refresh(connection_id, snap["headers"], tokens)


def _grant(tokens: dict, headers: dict) -> Grant:
    return Grant(access_token=tokens["accessToken"], base_url=str(tokens["baseUrl"]).rstrip("/"), headers=dict(headers))


def _refresh(connection_id: str, headers: dict, tokens: dict) -> Grant:
    # The refresh token goes only to the gateway that issued it (the snapshot hands out a set
    # only while the entry still names that URL).
    base_url = str(tokens["baseUrl"]).rstrip("/")
    try:
        response = _post_json(_endpoint(base_url, "/auth/native/refresh"),
                              {"refresh_token": tokens["refreshToken"], "provider": tokens.get("provider") or ""},
                              headers)
    except httpx.HTTPError as exc:
        raise OAuthSignInError(f"Could not reach {base_url} to renew the sign-in: {exc}") from exc
    if response.status_code == 401:
        _drop_if_unchanged(connection_id, tokens)
        raise NotSignedIn("The gateway ended this sign-in; sign in again.")
    if response.status_code != 200:
        raise OAuthSignInError(f"{base_url} could not renew the sign-in ({response.status_code}).")
    rotated = parse_token_response(response)
    # A renewal continues the same login, so a reply that names none (a proxy dropped the header) keeps its id.
    if tokens.get("loginId"):
        rotated.setdefault("loginId", tokens["loginId"])
    elif not rotated.get("loginId"):
        rotated["legacyKey"] = tokens.get("legacyKey") or hashlib.sha256(tokens["accessToken"].encode()).hexdigest()
    current = _snapshot(connection_id)
    if not current["tokens"]:
        # Signed out, or re-pointed at another gateway meanwhile: this rotation belongs to neither.
        raise NotSignedIn("The connection changed while renewing its sign-in; sign in again.")
    if current["tokens"].get("accessToken") != tokens.get("accessToken"):
        # A sign-in (Desktop's or a browser's) replaced the tokens meanwhile: it wins, with the
        # address it was issued by.
        return _grant(current["tokens"], current["headers"])
    try:
        store.write_tokens(connection_id, rotated, issued_by=base_url)
    except (store.ConnectionStoreError, store.NoSuchConnection) as exc:
        # Re-pointed or removed while the remote answered: this rotation belongs to neither host.
        raise NotSignedIn("The connection changed while renewing its sign-in; sign in again.") from exc
    return Grant(access_token=rotated["accessToken"], base_url=base_url, headers=dict(headers))


def _drop_if_unchanged(connection_id: str, tokens: dict) -> None:
    current = store.read_tokens(connection_id) or {}
    if current.get("accessToken") == tokens.get("accessToken"):
        store.write_tokens(connection_id, None)
