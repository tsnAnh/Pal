"""Where a submitted secure form lands: the Hermes Vault, as ``VaultStore.add_item`` writes, or for a
login the owner's password manager (``agent/vault_backends/save_login.py``).

Values live only in the ``VaultWrite`` objects this module builds and are dropped by the caller
right after ``commit``. Nothing here formats a value into text, and a failure is reported by type
only, so no log line or exception can carry one.
"""
import logging
from dataclasses import dataclass, field
from typing import Mapping

from tools.secure_form_spec import IDENTIFIER_ROLES, FormField, FormSpec

logger = logging.getLogger(__name__)

MAX_VALUE_CHARS = 8192
_UNREDACTED_KEYS = frozenset({"identifier_type", "identifier"})


class FormRejected(Exception):
    """The values do not fit the form (a required field is empty, an unknown field, too long)."""


class VaultWriteFailed(Exception):
    """The Vault refused or could not store the values; nothing was kept."""


@dataclass(frozen=True)
class VaultWrite:
    field_ids: tuple[str, ...]
    kind: str
    label: str
    secret: dict = field(repr=False)
    origin: str | None = None


def _clean(spec: FormSpec, values: Mapping[str, str]) -> dict[str, str]:
    known = {f.id: f for f in spec.fields}
    if set(values) - set(known):
        raise FormRejected
    cleaned = {}
    for field_id, value in values.items():
        if not isinstance(value, str) or len(value) > MAX_VALUE_CHARS:
            raise FormRejected
        if value.strip():
            cleaned[field_id] = value
    if any(not f.optional and f.id not in cleaned for f in spec.fields):
        raise FormRejected
    return cleaned


def _api_key(spec: FormSpec, f: FormField, value: str) -> VaultWrite:
    label = f"{spec.service_name} {f.label}" if spec.kind == "connector" else f.label
    return VaultWrite((f.id,), "api_key", label, {"api_key": value})


def _login(spec: FormSpec, fields: list[FormField], cleaned: Mapping[str, str]) -> VaultWrite:
    by_role = {f.role: f for f in fields if f.role}
    identifier = next(by_role[role] for role in IDENTIFIER_ROLES if role in by_role)
    secret = {"identifier_type": identifier.role, "identifier": cleaned[identifier.id],
              "password": cleaned[by_role["password"].id]}
    used = [identifier, by_role["password"]]
    otp = by_role.get("otp_secret")
    if otp is not None and otp.id in cleaned:
        secret["otp_secret"] = cleaned[otp.id]
        used.append(otp)
    return VaultWrite(tuple(f.id for f in used), "login", spec.title, secret, spec.site)


def plan_writes(spec: FormSpec, values: Mapping[str, str]) -> list[VaultWrite]:
    if spec.kind == "takeover" or (spec.kind == "connector" and not spec.fields):
        if values:
            raise FormRejected
        return []
    cleaned = _clean(spec, values)
    writes = []
    fields = list(spec.fields)
    if spec.kind == "credential":
        writes.append(_login(spec, fields, cleaned))
        fields = [f for f in fields if f.role is None]
    writes.extend(_api_key(spec, f, cleaned[f.id]) for f in fields if f.id in cleaned)
    return writes


@dataclass(frozen=True)
class Committed:
    handles: dict[str, str]
    note: str = ""


def commit(writes: list[VaultWrite]) -> Committed:
    """The login goes last: a login created in a password manager is then never rolled back."""
    from agent.redact_vault_values import register_vault_redaction_value
    from agent.vault_backends.save_login import save_login
    from agent.vault_store import get_vault_store
    created: list[str] = []
    note = ""
    handles: dict[str, str] = {}
    failure = None
    try:
        store = get_vault_store()
        for write in sorted(writes, key=lambda w: w.kind == "login"):
            if write.kind == "login":
                # No approval card can open while the bot's turn waits on this form: the owner's submit is the yes.
                saved = save_login(write.label, write.secret, write.origin or "", confirm=lambda _manager: True)
                meta, note = saved.meta, saved.note or saved.place_note
            else:
                meta = store.add_item(write.kind, write.label, write.secret, write.origin)
                created.append(meta.id)
            handles.update({field_id: meta.id for field_id in write.field_ids})
    except Exception as exc:  # health: allow BLE001 -- a store error can quote the value; only its type is kept
        failure = type(exc).__name__
    if failure is not None:
        _rollback(created)
        logger.warning("secure form vault write failed: %s", failure)
        raise VaultWriteFailed
    for write in writes:
        for key, value in write.secret.items():
            if key not in _UNREDACTED_KEYS:
                register_vault_redaction_value(value)
    return Committed(handles, note)


def _rollback(created: list[str]) -> None:
    from agent.vault_store import get_vault_store
    for item_id in created:
        try:
            get_vault_store().remove_item(item_id)
        except Exception as exc:  # health: allow BLE001 -- the item may already be gone; log the type only
            logger.warning("secure form rollback failed: %s", type(exc).__name__)
