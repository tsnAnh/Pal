"""secure_form: the bot asks the owner, in the app, for values it must never see.

The owner's answers go from the app straight into the Hermes Vault. The model gets a status and
Vault item handles; arguments hold labels only, so a tool-call event carries no secret.
"""
import json
import logging
from typing import Any, Callable, Optional

from tools.connector_access import AccessUnreadable, State, ask, is_gated, listing
from tools.registry import registry, tool_error
from tools.secure_form_spec import FORM_TTL_S, FormArgError, parse_spec

logger = logging.getLogger(__name__)

MESSAGES = {
    "expired": ("The owner did not answer within 30 minutes and nothing was stored. Tell the owner you still need it "
                "and ask again when needed."),
    "cancelled": "The owner closed the form and nothing was stored. Do not ask again unless they bring it up.",
}
UNAVAILABLE = ("Nobody can fill a secure form from this run, so nothing was asked or stored. Tell the owner what "
               "you need and ask again in the app.")
_STATUSES = ("submitted", "cancelled", "expired")

SECURE_FORM_SCHEMA = {
    "name": "secure_form",
    "description": (
        "Ask the owner in their app for a secret or a hand-off, never in chat. "
        "Use it instead of asking in chat for an API key, a password, a one-time code or a sign-in, and before "
        "connecting a service that needs a key. The owner types into a private form; the values go straight into "
        "their Vault and you get only handles (Vault item ids) plus a status. You never see a value, so never "
        "include one in any argument. kinds: secret (fields for keys), credential (a site sign-in: one field with "
        "role email|phone|username, one with role password, optional otp_secret; site is the page address), "
        "takeover (steps for the owner to do in your browser, then hand back; no fields), connector (service is "
        "a catalog name; its key fields come from the catalog, not from you). Status submitted: use the handles "
        "with the vault tools. cancelled: respect it. expired: the owner did not answer in 30 minutes; tell them "
        "and ask again when needed. The call waits for the owner, up to 30 minutes. kind permission asks the owner to "
        "let you use one app (service is its id, purpose is one sentence on why): it never waits, the owner gets a card "
        "with Allow or Connect and Deny, and their answer arrives by itself as a new message, so go on with other work."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "kind": {"type": "string", "enum": ["secret", "credential", "takeover", "connector", "permission"]},
            "title": {"type": "string", "description": "Short heading of the form."},
            "purpose": {"type": "string", "description": "One sentence on why you need it."},
            "fields": {
                "type": "array", "minItems": 1, "maxItems": 8,
                "description": "secret and credential kinds only. Labels, never values.",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "label": {"type": "string"},
                        "secret": {"type": "boolean"},
                        "optional": {"type": "boolean"},
                        "help": {"type": "string"},
                        "placeholder": {"type": "string"},
                        "role": {"type": "string", "enum": ["email", "phone", "username", "password", "otp_secret"]},
                    },
                    "required": ["id", "label"],
                },
            },
            "site": {"type": "string", "description": "credential kind only: the page address you sign in to."},
            "steps": {"type": "array", "minItems": 1, "maxItems": 5, "items": {"type": "string"},
                      "description": "takeover kind only: what the owner should do."},
            "service": {"type": "string", "description": "connector and permission kinds only: the catalog name of the service."},
        },
        "required": ["kind", "title"],
    },
}


def _result(status: str, form_id: str, handles: dict, message: Optional[str]) -> str:
    body: dict[str, Any] = {"status": status, "form_id": form_id, "handles": handles}
    if message:
        body["message"] = message
    return json.dumps(body, ensure_ascii=False)


def _handles(raw: Any) -> dict[str, str]:
    if not isinstance(raw, dict):
        return {}
    return {key: value for key, value in raw.items() if isinstance(key, str) and isinstance(value, str)}


def _ask_permission(args: dict) -> str:
    service, purpose = args.get("service"), args.get("purpose")
    try:
        apps = listing()
    except AccessUnreadable:
        apps = []
    if not isinstance(service, str) or not (is_gated(service.strip()) or service.strip() in {app.slug for app, _found in apps}):
        known = {state.value: [app.slug for app, found in apps if found is state] for state in State}
        return tool_error("service must be the id of one app from this list.", apps=known)
    if not isinstance(purpose, str) or not purpose.strip():
        return tool_error("purpose is required: one sentence on why you need this app")
    verdict = ask(service.strip(), purpose, asked_directly=True, on_hosted=not is_gated(service.strip()))
    message = verdict.message or "You may already use this app. Nothing was asked."
    return _result(verdict.standing.value, "", {}, message)


def secure_form_tool(args: Any, callback: Optional[Callable[..., dict]] = None) -> str:
    if isinstance(args, dict) and args.get("kind") == "permission":
        return _ask_permission(args)
    try:
        spec = parse_spec(args)
    except FormArgError as exc:
        return tool_error(str(exc))
    if callback is None:
        return _result("cancelled", "", {}, UNAVAILABLE)
    try:
        outcome = callback(spec)
    except Exception:
        logger.warning("secure form could not be asked", exc_info=True)
        return _result("cancelled", "", {}, UNAVAILABLE)
    status = outcome.get("status") if isinstance(outcome, dict) else None
    if status not in _STATUSES:
        return _result("cancelled", "", {}, UNAVAILABLE)
    message = outcome.get("message") if isinstance(outcome.get("message"), str) else MESSAGES.get(status)
    handles = _handles(outcome.get("handles")) if status == "submitted" else {}
    form_id = outcome.get("form_id") if isinstance(outcome.get("form_id"), str) else ""
    return _result(status, form_id, handles, message)


registry.register(
    name="secure_form",
    toolset="secure_form",
    schema=SECURE_FORM_SCHEMA,
    handler=lambda args, **kw: secure_form_tool(args, callback=kw.get("callback")),
    emoji="🔐",
    execution_timeout=FORM_TTL_S + 60,
)
