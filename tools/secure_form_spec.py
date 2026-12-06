"""The secure form a bot asks the owner to fill in the app: its typed spec and argument parsing.

The spec holds labels and field names only. Whatever the owner types is a local of the submit
handler (``gateway/session_secure_form.py``) and never becomes part of a spec, a result or an event.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

FORM_TTL_S = 1800
KINDS = ("secret", "credential", "takeover", "connector")
IDENTIFIER_ROLES = ("email", "phone", "username")
ROLES = (*IDENTIFIER_ROLES, "password", "otp_secret")
MAX_FIELDS = 8
MAX_STEPS = 5
_FIELD_ID = re.compile(r"[A-Za-z0-9_.\-]{1,64}")
_LIMITS = {"title": 120, "purpose": 500, "label": 80, "help": 240, "placeholder": 80, "site": 300, "step": 200,
           "service": 80}


class FormArgError(ValueError):
    pass


@dataclass(frozen=True)
class FormField:
    id: str
    label: str
    secret: bool = True
    optional: bool = False
    help: str | None = None
    placeholder: str | None = None
    role: str | None = None

    def card(self) -> dict[str, Any]:
        card: dict[str, Any] = {"id": self.id, "label": self.label, "secret": self.secret, "optional": self.optional}
        if self.help:
            card["help"] = self.help
        if self.placeholder:
            card["placeholder"] = self.placeholder
        return card


@dataclass(frozen=True)
class FormSpec:
    kind: str
    title: str
    purpose: str | None = None
    fields: tuple[FormField, ...] = ()
    site: str | None = None
    steps: tuple[str, ...] = ()
    service: str | None = None
    service_name: str | None = None

    def card(self) -> dict[str, Any]:
        card: dict[str, Any] = {"form_kind": self.kind, "title": self.title,
                                "fields": [field.card() for field in self.fields]}
        for key, value in (("purpose", self.purpose), ("site", self.site), ("service", self.service),
                           ("service_name", self.service_name)):
            if value:
                card[key] = value
        if self.steps:
            card["steps"] = list(self.steps)
        return card


def _text(raw: Any, name: str, *, required: bool = False) -> str | None:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        if required:
            raise FormArgError(f"{name} is required")
        return None
    if not isinstance(raw, str):
        raise FormArgError(f"{name} must be a string")
    text = " ".join(raw.split())
    if len(text) > _LIMITS[name.rsplit(".", 1)[-1]]:
        raise FormArgError(f"{name} is too long (max {_LIMITS[name.rsplit('.', 1)[-1]]} characters)")
    return text


def _flag(raw: Any, name: str, default: bool) -> bool:
    if raw is None:
        return default
    if not isinstance(raw, bool):
        raise FormArgError(f"{name} must be true or false")
    return raw


def _field(raw: Any, index: int) -> FormField:
    where = f"fields[{index}]"
    if not isinstance(raw, dict):
        raise FormArgError(f"{where} must be an object")
    unknown = set(raw) - {"id", "label", "secret", "optional", "help", "placeholder", "role"}
    if unknown:
        raise FormArgError(f"{where} has unknown keys: {', '.join(sorted(map(str, unknown)))}")
    field_id = raw.get("id")
    if not isinstance(field_id, str) or not _FIELD_ID.fullmatch(field_id):
        raise FormArgError(f"{where}.id must be 1-64 letters, digits, '_', '-' or '.'")
    role = raw.get("role")
    if role is not None and role not in ROLES:
        raise FormArgError(f"{where}.role must be one of {', '.join(ROLES)}")
    return FormField(
        id=field_id, label=_text(raw.get("label"), f"{where}.label", required=True) or "",
        secret=_flag(raw.get("secret"), f"{where}.secret", True), optional=_flag(raw.get("optional"), f"{where}.optional", False),
        help=_text(raw.get("help"), f"{where}.help"), placeholder=_text(raw.get("placeholder"), f"{where}.placeholder"),
        role=role)


def _fields(raw: Any) -> tuple[FormField, ...]:
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_FIELDS:
        raise FormArgError(f"fields must be a list of 1 to {MAX_FIELDS} fields")
    fields = tuple(_field(item, index) for index, item in enumerate(raw))
    if len({field.id for field in fields}) != len(fields):
        raise FormArgError("field ids must be unique")
    return fields


def _check_credential(fields: tuple[FormField, ...]) -> None:
    roles = [field.role for field in fields if field.role]
    if sum(role in IDENTIFIER_ROLES for role in roles) != 1:
        raise FormArgError("a credential form needs exactly one field with role email, phone or username")
    if roles.count("password") != 1 or roles.count("otp_secret") > 1:
        raise FormArgError("a credential form needs exactly one password field and at most one otp_secret field")
    required = {field.role for field in fields if field.role in (*IDENTIFIER_ROLES, "password") and field.optional}
    if required:
        raise FormArgError("the identifier and password fields of a credential form cannot be optional")


def _site(raw: Any) -> str:
    site = _text(raw, "site", required=True) or ""
    from agent.vault_store import VaultError, normalize_origin
    try:
        normalize_origin(site)
    except VaultError:
        raise FormArgError("site must be the web address of the page being signed in to") from None
    return site


def _steps(raw: Any) -> tuple[str, ...]:
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_STEPS:
        raise FormArgError(f"steps must be a list of 1 to {MAX_STEPS} short steps")
    return tuple(_text(step, "step", required=True) or "" for step in raw)


def connector_fields(service: str) -> tuple[FormField, ...]:
    from hermes_cli.mcp_catalog import get_entry
    entry = get_entry(service)
    auth = getattr(entry, "auth", None)
    if auth is None or auth.type != "api_key":
        return ()
    return tuple(FormField(id=spec.name, label=spec.prompt or spec.name, secret=True, optional=not spec.required)
                 for spec in auth.env or [])


def parse_spec(args: Any) -> FormSpec:
    if not isinstance(args, dict):
        raise FormArgError("arguments must be an object")
    kind = args.get("kind")
    if kind not in KINDS:
        raise FormArgError(f"kind must be one of {', '.join(KINDS)}")
    allowed = {"kind", "title", "purpose", *{"secret": ("fields",), "credential": ("fields", "site"),
                                           "takeover": ("steps",), "connector": ("service",)}[kind]}
    if unknown := set(args) - allowed:
        raise FormArgError(f"{kind} forms do not take: {', '.join(sorted(map(str, unknown)))}")
    common = {"kind": kind, "title": _text(args.get("title"), "title", required=True) or "",
              "purpose": _text(args.get("purpose"), "purpose")}
    if kind == "takeover":
        return FormSpec(**common, steps=_steps(args.get("steps")))
    if kind == "connector":
        from tools.connectors.install_form import title_of
        service = _text(args.get("service"), "service", required=True) or ""
        return FormSpec(**common, service=service, service_name=title_of(service), fields=connector_fields(service))
    fields = _fields(args.get("fields"))
    if kind == "secret":
        if any(field.role for field in fields):
            raise FormArgError("roles belong to credential forms")
        return FormSpec(**common, fields=fields)
    _check_credential(fields)
    return FormSpec(**common, fields=fields, site=_site(args.get("site")))
