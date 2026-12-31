"""How the 1Password backend is signed in, behind one small interface.

``OnePasswordLoginBackend`` knows only ``SignIn``. ``ConnectionSignIn`` is the owner's connection
(``onepassword_connection.py``), ``ProfileSignIn`` the command line's own way.
"""

from __future__ import annotations

import os
from abc import ABC, abstractmethod
from pathlib import Path

from agent.vault_backends import unlock as _unlock
from agent.vault_backends.base import VaultSourceError, run_with_stdin_secret

_UNLOCK_TIMEOUT = 30.0


class SignIn(ABC):
    fill_mode: str = "auto"
    save_mode: str = "off"
    command_mode: str = "off"  # API keys in commands: only the owner's connection turns it on
    save_vault: str | None = None  # vault id a new login is created in; None: nowhere

    def blocked(self) -> VaultSourceError | None:
        return None

    @abstractmethod
    def signed_in(self) -> bool:
        """Status probe; never spawns ``op``."""

    @abstractmethod
    def credentials(self) -> dict[str, str] | None:
        """Environment that authenticates one ``op`` child, or None while signed out."""

    @abstractmethod
    def refused(self, *, rejected: bool) -> bool:
        """``op`` did not accept the credentials (``rejected``) or lost its session. True when the user can
        sign in again from here."""


class ProfileSignIn(SignIn):
    """The command line's way: a token in the profile's own secrets, else a master-password session."""

    def __init__(self, cfg: dict):
        from agent.secret_scope import get_secret

        self._account = str(cfg.get("account") or "")
        env_name = str(cfg.get("service_account_token_env") or "OP_SERVICE_ACCOUNT_TOKEN")
        self._service_token = get_secret(env_name, "") or ""

    def signed_in(self) -> bool:
        return bool(self._service_token) or _unlock.is_unlocked("onepassword")

    def credentials(self) -> dict[str, str] | None:
        if self._service_token:
            return {**self._account_env(), "OP_SERVICE_ACCOUNT_TOKEN": self._service_token}
        session_token = _unlock.get_session_token("onepassword")
        if not session_token:
            return None
        # op signin --raw prints the bare token; the env var name carries the account shorthand,
        # which op also accepts as plain OP_SESSION for the default account.
        return {**self._account_env(), f"OP_SESSION_{self._account}" if self._account else "OP_SESSION": session_token}

    def refused(self, *, rejected: bool) -> bool:
        if self._service_token:
            return False
        _unlock.lock("onepassword")
        return True

    def unlock(self, op: Path, env: dict[str, str], master_password: str) -> None:
        """Mint a session token from the master password (consumed on stdin, never argv)."""
        generation = _unlock.begin_unlock("onepassword")
        cmd = [str(op), "signin", "--raw"]
        if self._account:
            cmd += ["--account", self._account]
        proc = run_with_stdin_secret(cmd, env={**env, **self._account_env()}, secret=master_password,
                                     timeout=_UNLOCK_TIMEOUT, label="op")
        token = (proc.stdout or "").strip()
        if proc.returncode != 0 or not token:
            raise VaultSourceError("sign_in_rejected", "1Password did not accept the master password.")
        if not _unlock.store_session_token("onepassword", token, generation):
            raise RuntimeError("1Password was locked while unlocking; try again")

    def _account_env(self) -> dict[str, str]:
        from agent.secret_scope import get_secret

        # Connect credentials outrank OP_SERVICE_ACCOUNT_TOKEN inside op, so they must come from the
        # profile's own secret scope like the service token does — never from the launch environment.
        env = {k: v for k in ("OP_CONNECT_HOST", "OP_CONNECT_TOKEN") if (v := get_secret(k, ""))}
        if account := self._account or os.environ.get("OP_ACCOUNT"):
            env["OP_ACCOUNT"] = account
        return env
