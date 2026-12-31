"""The owner's 1Password connection: one service account token for the whole install.

The record is one item of an encrypted store of its own, ``<root>/vault/onepassword/``. No bot's vault lists
it, the bots' file tools refuse that directory, and every secret it holds is masked in what a model reads.
The vaults the token can read are the only vaults there are; 1Password enforces that.
"""

from __future__ import annotations

import json
import logging
import re
import threading
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

from agent.redact_vault_values import register_vault_redaction_value
from agent.vault_backends.base import VaultSourceError
from agent.vault_backends.onepassword_sign_in import ProfileSignIn, SignIn
from agent.vault_store import VaultStore

logger = logging.getLogger(__name__)

SLUG = "onepassword"
FIRST_CHOICE_VAULT = "Pal"

_LABEL = "1Password connection"
_RE_TOKEN = re.compile(r"ops_[A-Za-z0-9_\-+/=]+")
_guard = threading.RLock()


@dataclass(frozen=True)
class Vault:
    id: str
    name: str
    items: int | None = None


@dataclass(frozen=True)
class Connection:
    token: str = field(repr=False)
    vaults: tuple[Vault, ...] = ()
    save_vault: str | None = None  # None: the token can only read
    fill_mode: str = "auto"
    save_mode: str = "auto"
    command_mode: str = "off"
    rejected: bool = False


class ConnectionSignIn(SignIn):
    def __init__(self, connection: Connection):
        self._connection = connection
        self.fill_mode, self.save_mode = connection.fill_mode, connection.save_mode
        self.command_mode = connection.command_mode
        self.save_vault = connection.save_vault

    def blocked(self) -> VaultSourceError | None:
        if self._connection.rejected:
            return VaultSourceError("sign_in_rejected", "1Password no longer accepts the saved token. "
                                                        "The owner has to connect 1Password again.")
        if self.fill_mode == "off":
            return VaultSourceError("turned_off", "The owner turned off signing in with 1Password for bots.")
        return None

    def signed_in(self) -> bool:
        return True

    def credentials(self) -> dict[str, str]:
        return {"OP_SERVICE_ACCOUNT_TOKEN": self._connection.token}

    def refused(self, *, rejected: bool) -> bool:
        if rejected:
            _mark_rejected(self._connection.token)
        return False


def bot_may_use_connection() -> bool:
    """The owner's per-bot connector permission; one that cannot be read refuses."""
    from hermes_cli.shared_catalog import hosted_scope
    from tools.connector_access import AccessUnreadable, held

    if hosted_scope():
        return False
    try:
        return held()(SLUG)
    except AccessUnreadable:
        logger.warning("The connector permissions could not be read; 1Password stays closed for this bot", exc_info=True)
        return False


def sign_in_for(cfg: dict) -> SignIn:
    connection = load() if bot_may_use_connection() else None
    return ConnectionSignIn(connection) if connection else ProfileSignIn(cfg)


def _store_dir() -> Path:
    from hermes_cli.shared_catalog import hosted_scope, root_home
    from hermes_constants import get_hermes_home

    return (get_hermes_home() if hosted_scope() else root_home()) / "vault" / "onepassword"


def _stored() -> tuple[VaultStore, str | None]:
    store = VaultStore(_store_dir())
    if not (_store_dir() / "vault.json.enc").exists():
        return store, None
    return store, next((meta.id for meta in store.list_items() if meta.label == _LABEL), None)


def load() -> Connection | None:
    with _guard:
        store, item_id = _stored()
        if item_id is None:
            return None
        raw = json.loads(store.resolve_secret(item_id)["api_key"])
    register_vault_redaction_value(raw["token"])
    return Connection(**{**raw, "vaults": tuple(Vault(**v) for v in raw["vaults"])})


def save(connection: Connection) -> None:
    record = asdict(connection)
    if connection.command_mode == "off":  # a gateway rolled back to before this field can still load the record
        del record["command_mode"]
    secret = {"api_key": json.dumps(record)}
    register_vault_redaction_value(connection.token)
    with _guard:
        store, item_id = _stored()
        if item_id is None:
            store.add_item("api_key", _LABEL, secret)
        else:
            store.update_item(item_id, secret=secret)


def disconnect() -> bool:
    with _guard:
        store, item_id = _stored()
        return item_id is not None and store.remove_item(item_id)


def change_modes(**modes: str) -> Connection | None:
    with _guard:
        current = load()
        if current is None:
            return None
        changed = replace(current, **modes)
        save(changed)
        return changed


def _mark_rejected(token: str) -> None:
    with _guard:
        current = load()
        if current is not None and current.token == token and not current.rejected:
            save(replace(current, rejected=True))


def is_token(value: str) -> bool:
    return _RE_TOKEN.fullmatch(value) is not None
