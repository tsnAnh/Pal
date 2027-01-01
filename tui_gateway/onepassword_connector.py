from __future__ import annotations

from agent.vault_backends import onepassword_connection as store
from agent.vault_backends.base import VaultSourceError, _cfg, is_installed
from agent.vault_backends.onepassword import connect as check_and_store, forget_listings
from tools.mcp_connector_policy import GROUP_READ, GROUP_WRITE
from tui_gateway.contracts.connectors import (
    ConnectorDetailsPolicy,
    ConnectorDetailsResult,
    ConnectorDetailsTool,
    ConnectorErrorReason,
    OnePasswordDisconnectResult,
    OnePasswordStatusResult,
    OnePasswordVaultRow,
)

SLUG = store.SLUG
MANAGE_URL = "https://start.1password.com/developer-tools/active"
MODES = ("auto", "ask", "off")
# "API keys in commands" is addressed as its own slug, so an app that writes only read and write never touches it.
COMMANDS_SLUG = "onepassword_commands"
SLUGS = (SLUG, COMMANDS_SLUG)
MISSING_CLI = ("Your Pal server needs the 1Password command line tool (op) first. Install it on the server, then paste the "
               "token again.")
READ_ONLY = ("This token can only read, so new accounts are saved in the Pal vault. To save them in 1Password, create a "
             "service account with read and write access.")
REJECTED = "1Password no longer accepts the saved token. Create a new one and paste it here."
DISCONNECTED = ("Pal deleted the token here. Delete the service account in 1Password too, so the token stops working "
                "everywhere.")

_REASONS = {
    "sign_in_rejected": (4000, ConnectorErrorReason.invalid_token),
    "no_vault": (4000, ConnectorErrorReason.no_vault),
    "rate_limited": (5034, ConnectorErrorReason.rate_limited),
    "missing_cli": (4090, ConnectorErrorReason.needs_setup),
}
_FIELDS = {SLUG: {GROUP_READ: "fill_mode", GROUP_WRITE: "save_mode"}, COMMANDS_SLUG: {GROUP_READ: "command_mode"}}


class OnePasswordRpcError(Exception):
    def __init__(self, code: int, reason: ConnectorErrorReason, message: str):
        super().__init__(reason.value)
        self.code, self.reason, self.message = code, reason, message


def _require_owner() -> None:
    from tui_gateway.ws_legacy_fallback import connection_profile_home
    if connection_profile_home() is not None:
        raise OnePasswordRpcError(4030, ConnectorErrorReason.not_owner, "Only the owner can set up this app.")


def _status(connection: store.Connection | None) -> OnePasswordStatusResult:
    installed = is_installed(SLUG)
    if connection is None:
        return OnePasswordStatusResult(connected=False, cli_installed=installed, needs_reconnect=False,
                                       message=None if installed else MISSING_CLI)
    counts = [v.items for v in connection.vaults]
    message = (MISSING_CLI if not installed else REJECTED if connection.rejected
               else READ_ONLY if connection.save_vault is None else None)
    return OnePasswordStatusResult(
        connected=True, cli_installed=installed, needs_reconnect=connection.rejected,
        vaults=[OnePasswordVaultRow(name=v.name, items=v.items) for v in connection.vaults],
        items=sum(c for c in counts if c is not None) if None not in counts else None,
        saves_to=next((v.name for v in connection.vaults if v.id == connection.save_vault), None),
        read_only=connection.save_vault is None, message=message)


def status() -> OnePasswordStatusResult:
    _require_owner()
    return _status(store.load())


def connect(token: str) -> OnePasswordStatusResult:
    _require_owner()
    if not is_installed(SLUG):
        raise OnePasswordRpcError(*_REASONS["missing_cli"], MISSING_CLI)
    section = _cfg().get(SLUG)
    try:
        connection = check_and_store(token, section if isinstance(section, dict) else {})
    except VaultSourceError as exc:
        code, reason = _REASONS.get(exc.error_type, (5034, ConnectorErrorReason.check_unavailable))
        raise OnePasswordRpcError(code, reason, str(exc)) from None
    return _status(connection)


def disconnect() -> OnePasswordDisconnectResult:
    _require_owner()
    removed = store.disconnect()
    forget_listings()
    return OnePasswordDisconnectResult(removed=removed, message=DISCONNECTED, manage_url=MANAGE_URL)


def policy(connection: store.Connection | None, slug: str = SLUG) -> ConnectorDetailsPolicy:
    if connection is None:
        return ConnectorDetailsPolicy()
    if slug == COMMANDS_SLUG:
        return ConnectorDetailsPolicy(read=connection.command_mode if connection.command_mode in MODES else "off")
    return ConnectorDetailsPolicy(read=connection.fill_mode, write=connection.save_mode)


def details(slug: str = SLUG) -> ConnectorDetailsResult:
    if slug == COMMANDS_SLUG:
        return ConnectorDetailsResult(
            slug=slug, grouped=True, tools_known=True, skills=[], policy=policy(store.load(), slug), tools=[
                ConnectorDetailsTool(
                    name="use_api_key", title="API keys in commands", group=GROUP_READ,
                    description="Pal hides the key in what comes back. The command holds the real key and could "
                                "send it out.")])
    return ConnectorDetailsResult(slug=SLUG, grouped=True, tools_known=True, skills=[], policy=policy(store.load()), tools=[
        ConnectorDetailsTool(name="sign_in", title="Web sign-in and codes", group=GROUP_READ,
                             description="Sign in on a login's saved website and fill its 2-step code."),
        ConnectorDetailsTool(name="save_login", title="Saving accounts", group=GROUP_WRITE,
                             description="Save a login you enter in a private form to 1Password."),
    ])


def set_mode(group: str, mode: str, slug: str = SLUG) -> ConnectorDetailsPolicy:
    _require_owner()
    fields = _FIELDS[slug]
    if group not in fields or mode not in MODES:
        raise OnePasswordRpcError(4000, ConnectorErrorReason.invalid_policy, "That setting is not available for this group.")
    changed = store.change_modes(**{fields[group]: mode})
    if changed is None:
        raise OnePasswordRpcError(4041, ConnectorErrorReason.connection_not_found, "Connect this app first.")
    return policy(changed, slug)
