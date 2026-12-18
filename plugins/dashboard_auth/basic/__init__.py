"""BasicAuthProvider — username/password dashboard auth (no OAuth IDP).

Login is a credential form (``supports_password`` + ``complete_password_login``); cookies,
verify, refresh, ws-tickets and logout are the shared framework. Sessions are stateless
HMAC-signed tokens (no IDP, no database) whose key is derived from the signing secret AND the
configured credential, so changing the username or password ends every session; logout records
the login's session id in ``dashboard_auth/basic-revoked-sessions.json`` under the Hermes home,
which every renewal of that login carries, so a copied token of it stops working too. Passwords use stdlib scrypt and login always hashes
even for an unknown username (no username-enumeration timing oracle). Config: ``dashboard.
basic_auth.{username,password_hash|password,secret,session_ttl_seconds}`` or the
``HERMES_DASHBOARD_BASIC_AUTH_*`` env vars (env wins when non-empty; see ``_settings``).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from hermes_cli.config import (
    atomic_config_replace, cfg_get, get_config_path, read_user_config_raw, require_readable_config_before_write)
from hermes_cli import managed_scope
from hermes_cli.config_backend import CONFIG_MUTATION_LOCK, config_cache_version_or_none
from hermes_cli.dashboard_auth import (
    DashboardAuthProvider, InvalidCredentialsError, PasswordChangeUnavailableError, PasswordPolicyError,
    ProviderError, RefreshExpiredError, Session)
from hermes_constants import get_hermes_home, hermes_home_key
from plugins.dashboard_auth._shared import (
    NonInteractiveMixin, SkipRegistration, load_config_section, process_fallback_secret, process_unsaved_revocations,
    register_provider, resolve_env_or_cfg)
from utils import atomic_json_write, read_json_or_empty

logger = logging.getLogger(__name__)
_TAG = "dashboard-auth-basic"

# The middleware transparently refreshes via the 30-day refresh token when the
# access token lapses, so the TTL controls refresh frequency, not login length.
_DEFAULT_TTL_SECONDS = 12 * 60 * 60
_REFRESH_TTL_SECONDS = 30 * 24 * 60 * 60

# Interactive-login scrypt parameters (~16 MiB, a few ms); n must be a power of two.
_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_DKLEN = 32
_SCRYPT_SALT_BYTES = 16

# HMAC-SHA256 digest is appended to signed tokens as a fixed-length suffix
# (no separator — binary HMAC bytes can't be confused with a delimiter).
_SIG_LEN = hashlib.sha256().digest_size

_REVOKED_PATH = Path("dashboard_auth") / "basic-revoked-sessions.json"

_MIN_PASSWORD_CHARS = 12
_MAX_PASSWORD_CHARS = 1024
_ENV_PASSWORD_NAMES = ("HERMES_DASHBOARD_BASIC_AUTH_PASSWORD", "HERMES_DASHBOARD_BASIC_AUTH_PASSWORD_HASH")

LAST_SKIP_REASON: str = ""


# ---- Password hashing (stdlib scrypt) ----

def hash_password(password: str) -> str:
    """Return a ``scrypt$n$r$p$<salt_b64>$<dk_b64>`` hash string. Public so operators can
    precompute ``password_hash`` for config.yaml (the plaintext then never sits at rest):
    ``python -c "from plugins.dashboard_auth.basic import hash_password; print(hash_password('pw'))"``."""
    salt = secrets.token_bytes(_SCRYPT_SALT_BYTES)
    dk = hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P, dklen=_SCRYPT_DKLEN, maxmem=0)
    salt_b64, dk_b64 = base64.b64encode(salt).decode(), base64.b64encode(dk).decode()
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${salt_b64}${dk_b64}"


def _parse_password_hash(encoded: str) -> Optional[tuple[int, int, int, bytes, bytes]]:
    """``(n, r, p, salt, dk)`` from a ``scrypt$n$r$p$<salt_b64>$<dk_b64>`` string, or None when
    no password can ever verify against it (wrong shape or scheme, scrypt parameters
    ``hashlib.scrypt`` refuses, an empty digest)."""
    try:
        scheme, n_s, r_s, p_s, salt_b64, dk_b64 = encoded.split("$")
        n, r, p = int(n_s), int(r_s), int(p_s)
        salt, dk = base64.b64decode(salt_b64), base64.b64decode(dk_b64)
    except (ValueError, TypeError):
        return None
    if scheme != "scrypt" or n <= 1 or n & (n - 1) or r <= 0 or p <= 0 or not dk:
        return None
    return n, r, p, salt, dk


def validate_password_hash(encoded: str) -> bool:
    """Whether ``encoded`` is a hash some password can verify against. Checked when the
    provider loads, so a hash mangled on its way into config (``$`` segments expanded by a
    shell) declines the provider with a reason instead of serving a login nobody can pass.
    Runs one derivation under the verifier's own limits (``maxmem=0``), so well-formed
    parameters this runtime refuses (more memory than OpenSSL's default cap) count too."""
    parsed = _parse_password_hash(encoded)
    if parsed is None:
        return False
    n, r, p, salt, dk = parsed
    try:
        hashlib.scrypt(b"", salt=salt, n=n, r=r, p=p, dklen=len(dk), maxmem=0)
    except (ValueError, OverflowError, MemoryError):  # OverflowError: a parameter past C unsigned long
        return False
    return True


def _verify_password(password: str, encoded: str) -> bool:
    """Constant-time scrypt verify. False on any malformed hash string."""
    parsed = _parse_password_hash(encoded)
    if parsed is None:
        return False
    n, r, p, salt, expected = parsed
    try:
        actual = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=len(expected), maxmem=0)
    except (ValueError, OverflowError, MemoryError):
        return False
    return hmac.compare_digest(actual, expected)


# Verified against when the username is unknown so "no such user" and "wrong
# password" take comparable time.
_DUMMY_HASH = hash_password("dummy-password-for-constant-time-verify")


# ---- Token signing (stateless HMAC-signed blobs) ----

def _sign(payload: dict, secret: bytes) -> str:
    raw = json.dumps(payload, separators=(",", ":")).encode()
    sig = hmac.new(secret, raw, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(raw + sig).decode()


def _unsign(token: str, secret: bytes, kind: str) -> Optional[dict]:
    """Return the payload if the signature is valid, ``kind`` matches and it
    is unexpired; ``None`` otherwise (including on any decode error)."""
    try:
        blob = base64.urlsafe_b64decode(token.encode())
        if len(blob) <= _SIG_LEN:
            return None
        raw, sig = blob[:-_SIG_LEN], blob[-_SIG_LEN:]
        expected = hmac.new(secret, raw, hashlib.sha256).digest()
        if not hmac.compare_digest(sig, expected):
            return None
        payload = json.loads(raw)
    except Exception:
        return None
    if payload.get("kind") != kind or payload.get("exp", 0) <= int(time.time()):
        return None
    return payload


# ---- Provider ----

@dataclass(frozen=True)
class _Credential:
    username: str
    password_hash: str
    key: bytes


def _bind_credential(secret: bytes, username: str, password_hash: str, credential_id: str) -> _Credential:
    binding = b"\0".join((b"hermes-dashboard-basic-session", username.encode(), (credential_id or password_hash).encode()))
    return _Credential(username, password_hash, hmac.new(secret, binding, hashlib.sha256).digest())


def _outside_control_reason() -> str:
    if any(os.environ.get(name, "").strip() for name in _ENV_PASSWORD_NAMES):
        return "This password is set by the server's environment, so it can't be changed here."
    if any(key == "dashboard.basic_auth" or key.startswith("dashboard.basic_auth.")
           for key in managed_scope.managed_config_keys()):
        return "This sign-in is managed by your administrator, so its password can't be changed here."
    return ""


def _raw_basic_auth_section(path: Path) -> dict:
    section = cfg_get(read_user_config_raw(path), "dashboard", "basic_auth", default=None)
    return dict(section) if isinstance(section, dict) else {}


def _password_policy_problem(new_password: str, *, current_password: str, username: str) -> str:
    if len(new_password) < _MIN_PASSWORD_CHARS:
        return f"Choose a password with at least {_MIN_PASSWORD_CHARS} characters."
    if len(new_password) > _MAX_PASSWORD_CHARS:
        return f"Choose a password with at most {_MAX_PASSWORD_CHARS} characters."
    if hmac.compare_digest(new_password.encode("utf-8"), current_password.encode("utf-8")):
        return "Choose a password that is different from your current one."
    if hmac.compare_digest(new_password.casefold().encode("utf-8"), username.casefold().encode("utf-8")):
        return "Choose a password that is not your username."
    return ""


class BasicAuthProvider(NonInteractiveMixin, DashboardAuthProvider):
    """Username/password provider with stateless HMAC-signed sessions."""

    name = "basic"
    display_name = "Username & Password"
    supports_password = True
    single_account = True  # one configured username
    supports_password_change = True
    # Used refresh tokens stay valid (stateless, no reuse detection), so the gate's replay cache
    # would only let a cached rotation outlive a logout: every replay goes to the sid check.
    refresh_reuse_detection = False
    _NOT_INTERACTIVE = "BasicAuthProvider is password-only; use complete_password_login."
    _NO_START_LOGIN = (
        "BasicAuthProvider is password-only; there is no OAuth redirect flow. "
        "The login page POSTs to /auth/password-login instead.")

    def __init__(self, *, username: str, password_hash: str, secret: bytes, ttl_seconds: int = _DEFAULT_TTL_SECONDS,
                 credential_id: str = "") -> None:
        """*credential_id* is a restart-stable form of the credential (the configured plaintext when
        ``password_hash`` was hashed in-memory with a random salt); it defaults to ``password_hash``.
        Tokens are signed with a key derived from it, so a changed username or password ends every
        session even when ``secret`` stays the same."""
        if not username:
            raise ValueError("username must be non-empty")
        if not password_hash:
            raise ValueError("password_hash must be non-empty")
        if not validate_password_hash(password_hash):
            raise ValueError(
                "password_hash is malformed; expected "
                "scrypt$n$r$p$<salt_b64>$<dk_b64>"
            )
        if len(secret) < 16:
            raise ValueError("secret must be at least 16 bytes")
        self._base_secret = secret
        self._cred = _bind_credential(secret, username, password_hash, credential_id)
        self._ttl = max(60, int(ttl_seconds))
        self._revoked_path = get_hermes_home() / _REVOKED_PATH
        self._revoked: dict[str, int] = {}
        self._unsaved_revoked = process_unsaved_revocations(hermes_home_key())
        self._config_path = get_config_path()
        self._managed_reason = _outside_control_reason()
        self._lock = threading.Lock()
        self._config_seen = config_cache_version_or_none(self._config_path)
        self._config_section = self._read_config_section()

    @property
    def _password_hash(self) -> str:
        return self._cred.password_hash

    # ---- password login ----------------------------------------------------

    def complete_password_login(self, *, username: str, password: str) -> Session:
        cred = self._current_credential()
        if not self._credentials_match(cred, username, password):
            raise InvalidCredentialsError("invalid username or password")
        return self._mint_session(cred, cred.username)

    def change_password(self, *, user_id: str, current_password: str, new_password: str) -> Session:
        if self._managed_reason:
            raise PasswordChangeUnavailableError(self._managed_reason)
        with self._lock:
            self._sync_with_config_locked(config_cache_version_or_none(self._config_path))
            cred = self._cred
            if not self._credentials_match(cred, user_id, current_password):
                raise InvalidCredentialsError("current password is wrong")
            problem = _password_policy_problem(new_password, current_password=current_password, username=cred.username)
            if problem:
                raise PasswordPolicyError(problem)
            new_hash = hash_password(new_password)
            section = self._persist_password_hash(new_hash)
            self._cred = _bind_credential(self._base_secret, cred.username, new_hash, "")
            self._config_section = section
            self._config_seen = config_cache_version_or_none(self._config_path)
            fresh = self._cred
        logger.info("dashboard-auth-basic: password changed; every earlier session has ended")
        return self._mint_session(fresh, fresh.username)

    # ---- session lifecycle -------------------------------------------------

    def verify_session(self, *, access_token: str) -> Optional[Session]:
        payload = _unsign(access_token, self._current_credential().key, "access")
        if payload is None or self._is_revoked(payload):
            return None
        return self._session(str(payload.get("sub", "")), int(payload["exp"]), access_token, "")

    def refresh_session(self, *, refresh_token: str) -> Session:
        if not refresh_token:
            raise RefreshExpiredError("no refresh token present in session")
        cred = self._current_credential()
        payload = _unsign(refresh_token, cred.key, "refresh")
        if payload is None or self._is_revoked(payload):
            raise RefreshExpiredError("refresh token expired or invalid")
        return self._mint_session(cred, str(payload.get("sub", cred.username)), str(payload["sid"]))

    def revoke_session(self, *, refresh_token: str) -> None:
        # Ends this login and every token renewed from it (they share its ``sid``); other logins
        # stay. Must not raise: a failed write still revokes in this process.
        self._revoke(_unsign(refresh_token, self._current_credential().key, "refresh") if refresh_token else None)

    def revoke_access_session(self, *, access_token: str) -> None:
        # With ``session_ttl_seconds`` above the refresh TTL, the access token is all a late logout has.
        self._revoke(_unsign(access_token, self._current_credential().key, "access") if access_token else None)

    # ---- internals ---------------------------------------------------------

    @staticmethod
    def _credentials_match(cred: _Credential, username: str, password: str) -> bool:
        # Always run a scrypt verify (real hash if the username matches, else the dummy) and compare
        # the username with compare_digest too, so neither the username nor its length leaks via timing.
        username_ok = hmac.compare_digest(username.encode("utf-8"), cred.username.encode("utf-8"))
        password_ok = _verify_password(password, cred.password_hash if username_ok else _DUMMY_HASH)
        return username_ok and password_ok

    def _current_credential(self) -> _Credential:
        if self._managed_reason:
            return self._cred
        version = config_cache_version_or_none(self._config_path)
        if version != self._config_seen:
            with self._lock:
                self._sync_with_config_locked(version)
        return self._cred

    def _sync_with_config_locked(self, version: Optional[tuple]) -> None:
        if version == self._config_seen:
            return
        self._config_seen = version
        section = self._read_config_section()
        if section is None or section == self._config_section:
            return
        try:
            settings = _settings(section)
        except SkipRegistration as skip:
            logger.warning("dashboard-auth-basic: config.yaml no longer holds a usable credential (%s); "
                           "keeping the current one until restart", skip.reason)
            return
        if str(section.get("secret") or "") != str((self._config_section or {}).get("secret") or ""):
            self._base_secret = settings["secret"]
        self._cred = _bind_credential(
            self._base_secret, settings["username"], settings["password_hash"], settings["credential_id"])
        self._ttl = max(60, int(settings["ttl_seconds"]))
        self._config_section = section
        logger.info("dashboard-auth-basic: reloaded the credential from config.yaml")

    def _read_config_section(self) -> Optional[dict]:
        try:
            return _raw_basic_auth_section(self._config_path)
        # health: allow BLE001 -- an unreadable or malformed config.yaml keeps the current credential; logged
        except Exception as exc:
            logger.warning("dashboard-auth-basic: could not read %s (%s); keeping the current credential",
                           self._config_path, type(exc).__name__)
            return None

    def _persist_password_hash(self, new_hash: str) -> dict:
        try:
            with CONFIG_MUTATION_LOCK:
                doc: dict[str, Any] = require_readable_config_before_write(self._config_path)
                dashboard = doc.get("dashboard")
                if not isinstance(dashboard, dict):
                    dashboard = doc["dashboard"] = {}
                section = dashboard.get("basic_auth")
                if not isinstance(section, dict):
                    section = dashboard["basic_auth"] = {}
                section["password_hash"] = new_hash
                section.pop("password", None)
                atomic_config_replace(self._config_path, doc)
        except (OSError, RuntimeError, ValueError) as exc:
            logger.warning("dashboard-auth-basic: could not save the new password to %s (%s)",
                           self._config_path, type(exc).__name__)
            raise ProviderError("the new password could not be saved") from exc
        return dict(section)

    def _revoke(self, payload: Optional[dict]) -> None:
        if payload is None or not payload.get("sid"):
            return
        now = int(time.time())
        self._load_revoked()
        # Any token of this login was minted before now, so none outlives now + its longest TTL
        # (``session_ttl_seconds`` may exceed the refresh TTL).
        self._revoked = {sid: exp for sid, exp in self._revoked.items() if exp > now}
        self._revoked[str(payload["sid"])] = now + max(self._ttl, _REFRESH_TTL_SECONDS)
        snapshot = dict(self._revoked)
        try:
            atomic_json_write(self._revoked_path, snapshot, mode=0o600)
        except OSError as exc:
            self._unsaved_revoked.record(snapshot, now)
            logger.warning("dashboard-auth-basic: could not persist the revoked session (%s); "
                           "it stays revoked until this process exits", exc)
        else:
            self._unsaved_revoked.discard_persisted(snapshot)

    def _load_revoked(self) -> None:
        """Merge the revocation file (another process sharing the secret, or this one before a
        restart, may have written it) plus any in-process revocations whose disk write failed.
        Read every time: a replacement can keep the old mtime on a coarse-timestamp filesystem,
        and skipping it would also let this process's next write drop that revocation. The file
        only holds unexpired logouts, so the read is small."""
        stored = read_json_or_empty(self._revoked_path)
        self._revoked.update({str(k): v for k, v in stored.items() if isinstance(v, int)})
        for sid, exp in self._unsaved_revoked.snapshot(int(time.time())).items():
            if exp > self._revoked.get(sid, 0):
                self._revoked[sid] = exp

    def _is_revoked(self, payload: dict) -> bool:
        sid = payload.get("sid")
        if not sid:
            return True
        self._load_revoked()
        return self._revoked.get(str(sid), 0) > int(time.time())

    def _mint_session(self, cred: _Credential, user_id: str, sid: str = "") -> Session:
        # ``jti`` gives every session its own tokens, even two minted in one second: a listener that
        # drops a session's tokens (the Webapp's sign-out) must not get them back from a later login.
        # ``sid`` names the login and survives renewals, so logout can revoke the whole chain.
        now = int(time.time())
        exp = now + self._ttl
        jti = secrets.token_urlsafe(16)
        sid = sid or secrets.token_urlsafe(16)
        claims = {"sub": user_id, "jti": jti, "sid": sid}
        return self._session(
            user_id, exp,
            _sign({**claims, "kind": "access", "exp": exp}, cred.key),
            _sign({**claims, "kind": "refresh", "exp": now + _REFRESH_TTL_SECONDS}, cred.key))

    def _session(self, user_id: str, exp: int, access_token: str, refresh_token: str) -> Session:
        return Session(
            user_id=user_id, email="", display_name=user_id, org_id="", provider=self.name,
            expires_at=exp, access_token=access_token, refresh_token=refresh_token)


# ---- Plugin entry point ----

def _load_config_basic_auth_section() -> dict:
    return load_config_section(logger, _TAG, "dashboard", "basic_auth")


# Shell syntax that was written to .env/config without being run, e.g. a
# ``$(openssl rand -base64 32)`` line inside a quoted heredoc, or the command (or a doc
# placeholder naming it) pasted in place of its output. Base64 and hex never contain
# these (nor a space), and everyone who copied the same line would share the same key.
_UNEXPANDED_SHELL_MARKERS = ("$(", "`", "openssl rand")

# The error above only reaches the log files, not the console of ``hermes serve`` /
# ``hermes dashboard``; one stderr line per process makes it visible there too.
_shell_text_secret_reported = False


def _resolve_secret(cfg_section: dict) -> bytes:
    """Resolve the token-signing secret (base64, hex, or raw text). When unset, generates
    a random per-process secret (sessions then don't survive a restart or span multiple
    workers — logged at INFO). A value holding unexpanded shell text is never used as the
    key: it is logged as an error and replaced by a random per-process secret."""
    raw = resolve_env_or_cfg("HERMES_DASHBOARD_BASIC_AUTH_SECRET", cfg_section.get("secret"))
    if not raw:
        logger.info(
            "dashboard-auth-basic: no 'secret' configured; generating a random "
            "per-process signing key. Sessions will not survive a restart or span "
            "multiple workers. Set dashboard.basic_auth.secret (or "
            "HERMES_DASHBOARD_BASIC_AUTH_SECRET) for stable sessions.")
        return process_fallback_secret(hermes_home_key())
    if any(marker in raw for marker in _UNEXPANDED_SHELL_MARKERS):
        logger.error(
            "dashboard-auth-basic: the configured signing secret contains unexpanded shell "
            "text (such as '$(openssl rand -base64 32)') instead of a random value, so it "
            "is ignored and a random per-process signing key is used. Set "
            "HERMES_DASHBOARD_BASIC_AUTH_SECRET (or dashboard.basic_auth.secret) to the "
            "output of 'openssl rand -base64 32' to keep sessions across restarts.")
        global _shell_text_secret_reported
        if not _shell_text_secret_reported:
            _shell_text_secret_reported = True
            print(
                "hermes: dashboard login: HERMES_DASHBOARD_BASIC_AUTH_SECRET (or "
                "dashboard.basic_auth.secret) holds shell text instead of a random value; "
                "using a per-process key, so sessions end on restart. Replace it with the "
                "output of: openssl rand -base64 32", file=sys.stderr, flush=True)
        return process_fallback_secret(hermes_home_key())
    for decoder in (base64.b64decode, bytes.fromhex):
        try:
            decoded = decoder(raw)
            if len(decoded) >= 16:
                return decoded
        except (ValueError, TypeError):
            pass
    return raw.encode("utf-8")


def _settings(section: Optional[dict] = None) -> dict:
    """Resolve BasicAuthProvider kwargs from env and *section* (default: the loaded config's
    ``dashboard.basic_auth``); raises ``SkipRegistration``."""
    if section is None:
        section = _load_config_basic_auth_section()

    def setting(env_name: str, cfg_key: str) -> str:
        return resolve_env_or_cfg(env_name, section.get(cfg_key, ""))

    username = setting("HERMES_DASHBOARD_BASIC_AUTH_USERNAME", "username")
    password_hash = setting("HERMES_DASHBOARD_BASIC_AUTH_PASSWORD_HASH", "password_hash")
    plaintext = setting("HERMES_DASHBOARD_BASIC_AUTH_PASSWORD", "password")
    ttl_raw = setting("HERMES_DASHBOARD_BASIC_AUTH_TTL_SECONDS", "session_ttl_seconds")
    if not username:
        raise SkipRegistration(
            "dashboard.basic_auth.username is not set (and HERMES_DASHBOARD_BASIC_AUTH_USERNAME "
            "is empty). Run `hermes webapp password` (or set dashboard.basic_auth.username and "
            "password_hash in config.yaml) to enable username/password sign-in, or configure an "
            "OAuth provider.")
    if not password_hash and not plaintext:
        raise SkipRegistration(
            "dashboard.basic_auth.username is set but neither password_hash nor password "
            "is configured. Provide one of them (password_hash is preferred — compute it "
            "with plugins.dashboard_auth.basic.hash_password).",
            level="warning")
    # Precedence: env password (hashed in-memory) overrides any config password_hash so
    # operators can rotate without editing config; a config password_hash wins over a
    # config-only plaintext password (preferred at-rest form).
    plaintext_from_env = os.environ.get("HERMES_DASHBOARD_BASIC_AUTH_PASSWORD", "").strip()
    # The in-memory hash of a plaintext password is salted afresh each start; the plaintext is
    # the stable form that binds sessions to the credential (see BasicAuthProvider.__init__).
    credential_id = plaintext_from_env or (plaintext if not password_hash else "")
    if plaintext_from_env:
        password_hash = hash_password(plaintext_from_env)
        logger.info("dashboard-auth-basic: hashed env-supplied password in-memory (overrides any config password_hash).")
    elif not password_hash:
        password_hash = hash_password(plaintext)
        logger.info(
            "dashboard-auth-basic: hashed plaintext password in-memory. "
            "For production, precompute dashboard.basic_auth.password_hash "
            "and remove the plaintext password from config.")
    if not validate_password_hash(password_hash):
        source = ("HERMES_DASHBOARD_BASIC_AUTH_PASSWORD_HASH"
                  if os.environ.get("HERMES_DASHBOARD_BASIC_AUTH_PASSWORD_HASH", "").strip()
                  else "dashboard.basic_auth.password_hash")
        raise SkipRegistration(
            f"{source} is malformed, so no password could sign in; expected "
            "scrypt$n$r$p$<salt_b64>$<dk_b64> exactly as hash_password prints it. "
            "If it passed through a shell, single-quote it so its '$' segments are not expanded.",
            level="warning")
    try:
        ttl = int(ttl_raw) if ttl_raw else _DEFAULT_TTL_SECONDS
    except ValueError:
        ttl = _DEFAULT_TTL_SECONDS
    return {"username": username, "password_hash": password_hash, "secret": _resolve_secret(section), "ttl_seconds": ttl,
            "credential_id": credential_id}


def register(ctx) -> None:
    """Register ``BasicAuthProvider`` when username + (password or
    password_hash) are configured."""
    global LAST_SKIP_REASON
    LAST_SKIP_REASON = ""
    kwargs, LAST_SKIP_REASON = register_provider(ctx, logger, _TAG, BasicAuthProvider, _settings)
    if kwargs is not None:
        logger.info("dashboard-auth-basic: registered password provider (username=%s)", kwargs["username"])
