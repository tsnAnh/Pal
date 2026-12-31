"""1Password Login items as a vault backend (``op`` CLI).

Sign-in is ``onepassword_sign_in.SignIn``. List: ``op item list --categories Login --format json`` → title,
urls, username, vault, kept in memory briefly because 1Password limits requests per day. Resolve:
``op item get <id> --vault <vault-id> ...`` (service accounts reject an item read without a vault query).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from agent.redact_vault_values import register_vault_redaction_value
from agent.secret_sources.base import run_cli
from agent.secret_sources.onepassword import _OP_ENV_ALLOWLIST, _scrub, find_op
from agent.vault_backends.base import LoginBackend, UnlockRequired, VaultSourceError, run_with_stdin_secret
from agent.vault_backends.onepassword_connection import (
    FIRST_CHOICE_VAULT, Connection, ConnectionSignIn, Vault, is_token, load, save, sign_in_for)
from agent.vault_backends.onepassword_sign_in import ProfileSignIn, SignIn
from agent.vault_store import VaultItemMeta, normalize_origin, normalize_otp_secret

_TIMEOUT = 30.0

LISTING_TTL_S = 300.0
PROBE_TITLE = "Pal connection check (safe to delete)"
_MAX_PROBED_VAULTS = 5
_API_KEY_CATEGORY = "API Credential"

_SESSION_WORDS = ("session", "sign in", "not signed in")
_PROBLEMS = (  # first match wins
    ("sign_in_rejected", ("decodesacredentials", "deserializeserviceaccountauthtoken", "seed length",
                          "service account deleted", "signin credentials are not compatible", "token has expired",
                          "unauthorized", "(401)"),
     "1Password did not accept the sign-in. The owner has to sign in to 1Password again."),
    ("no_access", ("forbidden", "missing permission", "do not have permission", "(403)", "isn't a vault"),
     "1Password does not allow this with the current sign-in."),
    ("item_not_found", ("isn't an item",), "This login is no longer in 1Password. List logins again."),
    ("unreachable", ("dial tcp", "no such host", "timeout", "timed out", "connection", "network", "i/o"),
     "1Password could not be reached. Try again in a few minutes."),
)


def _problem(stderr: str) -> VaultSourceError:
    err = stderr.lower()
    if "(429)" in err or "too many requests" in err:
        wait = re.search(r"retry in ((?:\d+ (?:hours?|minutes?|seconds?)(?: and )?)+)", err)
        when = f"Try again in {wait[1].strip()}." if wait else "Try again later."
        return VaultSourceError("rate_limited", f"1Password's request limit for this account is used up. {when}")
    for error_type, needles, message in _PROBLEMS:
        if any(needle in err for needle in needles):
            return VaultSourceError(error_type, message)
    return VaultSourceError("backend_unavailable", "1Password could not complete the request.")


@dataclass(frozen=True)
class _Listing:
    """Names and ids only, never a password or a code."""

    metas: tuple[VaultItemMeta, ...]
    item_vaults: dict[str, str] = field(default_factory=dict)  # item id -> vault id


_listings_guard = threading.Lock()
_listings: dict[str, tuple[float, _Listing]] = {}


def _recall(key: str) -> _Listing | None:
    with _listings_guard:
        now = time.monotonic()
        for stale in [k for k, (at, _listing) in _listings.items() if now - at > LISTING_TTL_S]:
            del _listings[stale]
        return _listings[key][1] if key in _listings else None


def forget_listings() -> None:
    with _listings_guard:
        _listings.clear()


class OnePasswordLoginBackend(LoginBackend):
    name = "onepassword"
    display_name = "1Password"
    prefix = "op:"
    needs_unlock = True
    master_password_in_app = False

    def __init__(self, cfg: Optional[dict] = None, sign_in: Optional[SignIn] = None):
        self.cfg = cfg or {}
        self.sign_in = sign_in or sign_in_for(self.cfg)
        self.fill_mode, self.save_mode = self.sign_in.fill_mode, self.sign_in.save_mode
        self.command_mode = self.sign_in.command_mode

    def blocked(self) -> Optional[VaultSourceError]:
        return self.sign_in.blocked()

    def _op(self) -> Path:
        from hermes_cli.profiles_run_elsewhere import run_elsewhere_refusal
        if (refused := run_elsewhere_refusal()) is not None:  # that backend writes the binary_path named here
            raise RuntimeError(refused)
        op = find_op(str(self.cfg.get("binary_path") or ""))
        if op is None:
            raise VaultSourceError("missing_cli", "The 1Password command line tool (op) is not installed on this server.")
        return op

    def _env(self) -> dict[str, str]:
        env = {k: os.environ[k] for k in _OP_ENV_ALLOWLIST if k in os.environ
               and k != "OP_ACCOUNT" and not k.startswith("OP_CONNECT_")}
        env["NO_COLOR"] = "1"
        return env

    def is_unlocked(self) -> bool:
        return self.sign_in.signed_in()

    def unlock(self, master_password: str) -> None:
        if not isinstance(self.sign_in, ProfileSignIn):
            raise RuntimeError("1Password is not unlocked with a master password here.")
        self.sign_in.unlock(self._op(), self._env(), master_password)

    def _credentials(self) -> dict[str, str]:
        credentials = self.sign_in.credentials()
        if credentials is None:
            raise UnlockRequired(self)
        return credentials

    def _run(self, *args: str, stdin_secret: Optional[str] = None) -> str:
        env = {**self._env(), **self._credentials()}
        argv = [str(self._op()), *args]
        try:
            proc = (run_cli(argv, env=env, timeout=_TIMEOUT, label="op", timeout_message="op timed out",
                            stdin=subprocess.DEVNULL) if stdin_secret is None else
                    run_with_stdin_secret(argv, env=env, secret=stdin_secret, timeout=_TIMEOUT, label="op"))
        except RuntimeError:
            raise VaultSourceError("unreachable", "1Password did not answer in time. Try again in a few minutes.") from None
        if proc.returncode == 0:
            return proc.stdout or ""
        err = _scrub(proc.stderr or "")
        problem = _problem(err)
        rejected = problem.error_type == "sign_in_rejected"
        lost_session = problem.error_type == "backend_unavailable" and any(w in err.lower() for w in _SESSION_WORDS)
        if (rejected or lost_session) and self.sign_in.refused(rejected=rejected):
            raise UnlockRequired(self)
        raise problem

    # ── backend contract ───────────────────────────────────────────────────
    def _listing(self, *, refresh: bool = False) -> _Listing:
        if (blocked := self.blocked()) is not None:
            raise blocked
        return self._listed("Login", self._meta, refresh=refresh)

    def _listed(self, category: str, meta_of, *, refresh: bool) -> _Listing:
        from hermes_constants import get_hermes_home

        identity = [str(get_hermes_home()), category, sorted(self._credentials().items())]
        key = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
        if not refresh and (known := _recall(key)) is not None:
            return known
        raw = json.loads(self._run("item", "list", "--categories", category, "--format", "json") or "[]")
        items = [i for i in raw if isinstance(i, dict) and i.get("id")] if isinstance(raw, list) else []
        listing = _Listing(tuple(meta for i in items if (meta := meta_of(i)) is not None),
                           {str(i["id"]): str((i.get("vault") or {}).get("id") or "") for i in items})
        with _listings_guard:
            _listings[key] = (time.monotonic(), listing)
        return listing

    def _meta(self, item: dict) -> Optional[VaultItemMeta]:
        origins = _all_origins([str(u["href"]) for u in item.get("urls") or [] if isinstance(u, dict) and u.get("href")])
        if not origins:
            return None
        username = str(item.get("additional_information") or "").strip() or None
        return VaultItemMeta(
            id=f"{self.prefix}{item['id']}", kind="login", label=str(item.get("title") or origins[0]),
            origin=origins[0], created_at=str(item.get("created_at") or ""),
            identifier_type="username" if username else None, identifier=username,
            allowed_origins=_web_origins(origins))

    def list_items(self) -> list[VaultItemMeta]:
        return list(self._listing().metas) if self.is_unlocked() else []

    def get_meta(self, handle: str) -> Optional[VaultItemMeta]:
        if not self.is_unlocked():
            return None
        item_id = handle.removeprefix(self.prefix)
        listing = self._listing()
        if item_id not in listing.item_vaults:
            listing = self._listing(refresh=True)
        return next((m for m in listing.metas if m.id == handle), None)

    def _item_selector(self, handle: str) -> list[str]:
        """``op item get`` target for a listed login. A service account must name the item's vault
        (``--vault``) and ``item list`` reports it, so the vault comes from the same listing that
        proved the handle is a Login item; a handle nothing listed is refused before any secret read."""
        item_id = handle.removeprefix(self.prefix)
        listing = self._listing()
        if item_id not in listing.item_vaults:
            listing = self._listing(refresh=True)
        if item_id not in listing.item_vaults:
            raise VaultSourceError("item_not_found", "1Password login not found; list logins again.")
        vault_id = listing.item_vaults[item_id]
        return [item_id, "--vault", vault_id] if vault_id else [item_id]

    def resolve_password(self, handle: str) -> str:
        return self._run("item", "get", *self._item_selector(handle),
                         "--fields", "label=password", "--reveal").rstrip("\r\n")

    def resolve_otp(self, handle: str) -> Optional[str]:
        # `--otp` mints the current TOTP from the item's one-time-password field; items without one error out.
        try:
            code = self._run("item", "get", *self._item_selector(handle), "--otp").strip()
        except Exception:
            return None
        return code if code.isdigit() else None

    # ── API keys for commands (``tools.command_api_key`` asks the owner's permission first) ──
    def list_api_keys(self, *, refresh: bool = False) -> list[VaultItemMeta]:
        return list(self._listed(_API_KEY_CATEGORY, self._api_key_meta, refresh=refresh).metas)

    def _api_key_meta(self, item: dict) -> VaultItemMeta:
        return VaultItemMeta(id=f"{self.prefix}{item['id']}", kind="api_key", label=str(item.get("title") or "API key"),
                             origin="", created_at=str(item.get("created_at") or ""))

    def resolve_api_key(self, handle: str) -> str:
        item_id = handle.removeprefix(self.prefix)
        vaults = self._listed(_API_KEY_CATEGORY, self._api_key_meta, refresh=False).item_vaults
        if item_id not in vaults:
            raise VaultSourceError("item_not_found", "That 1Password API Credential is no longer there.")
        selector = [item_id, "--vault", vaults[item_id]] if vaults[item_id] else [item_id]
        item = json.loads(self._run("item", "get", *selector, "--format", "json", "--reveal"))
        if item.get("category") != "API_CREDENTIAL":
            raise VaultSourceError("not_api_credential", "That 1Password item is not an API Credential.")
        value = next((f.get("value") for f in item.get("fields") or [] if f.get("id") == "credential"), None)
        if not isinstance(value, str) or not value:
            raise VaultSourceError("no_credential", "That API Credential has an empty credential field.")
        return value

    def save_login(self, label: str, secret: dict[str, str], origin: str) -> VaultItemMeta:
        """Create the login in the connection's save vault. The values travel on stdin only."""
        if (blocked := self.blocked()) is not None and blocked.error_type != "turned_off":
            raise blocked
        if self.sign_in.save_vault is None:
            raise VaultSourceError("read_only", "The 1Password connection can only read, so it takes no new logins.")
        origin = normalize_origin(origin)
        fields = [{"id": "username", "type": "STRING", "purpose": "USERNAME", "label": "username",
                   "value": secret["identifier"]},
                  {"id": "password", "type": "CONCEALED", "purpose": "PASSWORD", "label": "password",
                   "value": secret["password"]}]
        if otp_secret := normalize_otp_secret(secret.get("otp_secret") or ""):
            fields.append({"id": "one_time_password", "type": "OTP", "label": "one-time password",
                           "value": _otp_uri(otp_secret)})
        created = self._create({"title": label, "category": "LOGIN", "fields": fields}, self.sign_in.save_vault,
                               f"--url={origin}")
        forget_listings()
        return VaultItemMeta(id=f"{self.prefix}{created['id']}", kind="login", label=label, origin=origin,
                             created_at=str(created.get("created_at") or ""),
                             identifier_type=secret["identifier_type"], identifier=secret["identifier"],
                             has_otp=bool(otp_secret))

    def _create(self, template: dict, vault_id: str, *flags: str) -> dict:
        return json.loads(self._run("item", "create", "-", f"--title={template['title']}", *flags, f"--vault={vault_id}",
                                    "--format=json", stdin_secret=json.dumps(template)))

    # ── the owner's check ──────────────────────────────────────────────────
    def readable_vaults(self) -> tuple[Vault, ...]:
        """Every vault the sign-in reaches, with its item count: no item is read."""
        raw = json.loads(self._run("vault", "list", "--format", "json") or "[]")
        found = []
        for row in raw if isinstance(raw, list) else []:
            count = row.get("items")
            if not isinstance(count, int):
                count = json.loads(self._run("vault", "get", str(row["id"]), "--format", "json")).get("items")
            found.append(Vault(str(row["id"]), str(row.get("name") or ""), count if isinstance(count, int) else None))
        return tuple(found)

    def writable_vault(self, vaults: tuple[Vault, ...]) -> Optional[str]:
        """The vault new logins go to: the first choice by name, else the first that takes an item. ``op`` cannot
        report a token's write access, so a note without content is created and deleted again."""
        preferred = sorted(vaults, key=lambda v: v.name.strip().casefold() != FIRST_CHOICE_VAULT.casefold())
        for vault in preferred[:_MAX_PROBED_VAULTS]:
            try:
                note = self._create({"title": PROBE_TITLE, "category": "SECURE_NOTE", "fields": []}, vault.id)
                self._run("item", "delete", str(note["id"]), "--vault", vault.id)
            except VaultSourceError as exc:
                if exc.error_type != "no_access":
                    raise
                continue
            return vault.id
        return None


def connect(token: str, cfg: Optional[dict] = None) -> Connection:
    """Check the owner's token with 1Password and store it. Nothing is stored unless the check passes, so a
    bad token never replaces a working one."""
    token = token.strip()
    register_vault_redaction_value(token)
    if not is_token(token):
        raise VaultSourceError("sign_in_rejected", "That is not a 1Password service account token. It starts with ops_.")
    backend = OnePasswordLoginBackend(cfg, ConnectionSignIn(Connection(token)))
    try:
        vaults = backend.readable_vaults()
    except VaultSourceError as exc:
        if exc.error_type != "sign_in_rejected":
            raise
        raise VaultSourceError("sign_in_rejected", "1Password did not accept this token. Copy it again, or create a "
                                                   "new service account.") from None
    if not vaults:
        raise VaultSourceError("no_vault", "This token cannot open any vault. Create a service account that has access "
                                           "to a vault, then paste its token.")
    save_vault = backend.writable_vault(vaults)
    previous = load()
    connection = Connection(token, vaults, save_vault, **(
        {"fill_mode": previous.fill_mode, "save_mode": previous.save_mode,
         "command_mode": previous.command_mode} if previous else {}))
    save(connection)
    forget_listings()
    return connection


def _otp_uri(otp_secret: str) -> str:
    """The stored form (``agent.vault_store.normalize_otp_secret``) as the link 1Password reads."""
    seed, *parameters = otp_secret.split("|")
    if not parameters:
        return f"otpauth://totp/login?secret={seed}"
    digits, period, algorithm = parameters
    return f"otpauth://totp/login?secret={seed}&digits={digits}&period={period}&algorithm={algorithm}"


def _web_origins(origins: list[str]) -> tuple:
    """Fill targets are browser pages, so app URIs (``androidapp://`` etc.) never
    widen the fill set; an item whose only URI is an app URI keeps its single
    (unfillable-from-a-page) origin exactly as before."""
    web = tuple(o for o in origins if o.startswith(("http://", "https://")))
    return web or (origins[0],)


def _all_origins(urls: list[str]) -> list[str]:
    """Every normalized origin saved on the item, deduped, order preserved.

    A 1Password Login item can carry several websites; each of them is a place the
    user told 1Password the credential belongs, so all of them are valid fill targets.
    """
    out: list[str] = []
    for u in urls:
        try:
            origin = normalize_origin(u)
        except Exception:
            continue
        if origin not in out:
            out.append(origin)
    return out
