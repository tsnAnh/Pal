"""Where a login the owner just typed is saved: their password manager when it takes new logins, else the
local vault. Both the browser's save-login prompt and the app's private sign-in form end here."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from agent.vault_store import VaultItemMeta

LOCAL = "Pal vault"


@dataclass(frozen=True)
class SavedLogin:
    meta: VaultItemMeta
    saved_in: str
    note: str = ""

    @property
    def place_note(self) -> str:
        return "" if self.saved_in == LOCAL else f"The login was saved in {self.saved_in}."


def save_login(label: str, secret: dict[str, str], origin: str,
               confirm: Callable[[str], bool]) -> SavedLogin:
    """``confirm(manager name)`` gives the owner's answer where the manager is set to ask."""
    # health: allow PLC0415 -- tests patch these at their source; the call-time lookup keeps that patch effective
    from agent.redact_vault_values import register_vault_redaction_value
    from agent.vault_backends import UnlockRequired, enabled_backends
    from agent.vault_backends.base import VaultSourceError
    from agent.vault_store import get_vault_store

    for value in (secret["password"], secret.get("otp_secret")):
        register_vault_redaction_value(value)
    note = ""
    manager = next((b for b in enabled_backends() if b.save_mode != "off"), None)
    if manager is not None and manager.save_mode == "ask" and not confirm(manager.display_name):
        note = f"Saving to {manager.display_name} was not approved. The login was saved in the Pal vault instead."
    elif manager is not None:
        try:
            return SavedLogin(manager.save_login(label, secret, origin), manager.display_name)
        except VaultSourceError as exc:
            note = f"{exc} The login was saved in the Pal vault instead."
        except UnlockRequired:
            note = f"{manager.display_name} was locked. The login was saved in the Pal vault instead."
    return SavedLogin(get_vault_store().add_item("login", label, secret, origin), LOCAL, note)
