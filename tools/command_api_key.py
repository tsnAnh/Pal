from __future__ import annotations

import base64
import json
import logging
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, quote_plus

from agent.redact_vault_values import register_command_key_value
from hermes_cli.config import validate_env_var_name_for_write
from hermes_cli.profiles import get_active_profile_name
from terminal_backends import child_secret
from terminal_backends.hosted_scope import hosted_scope

logger = logging.getLogger(__name__)

API_KEY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "description": (
        "Give this one command a 1Password API Credential as an environment variable. You never see the key and "
        "it is hidden in output. Works on the bot's own server only. The command holds the real key and could "
        "send it out."),
    "properties": {
        "item": {"type": "string", "description": "Item handle from the api_keys list of the saved logins."},
        "env": {"type": "string", "description": "Variable name the command reads."},
    },
    "required": ["item", "env"],
}

_MODES = ("auto", "ask")
_MIN_KEY_CHARS = 8  # a shorter one cannot be masked without blanking ordinary output
_MAX_ASKED_CHARS = 600
_MAX_ASKED_LINES = 12
_ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_STEERING_PREFIXES = ("LD_", "DYLD_", "PYTHON", "HERMES_", "__HERMES", "OP_", "BASH_FUNC_", "GIT_CONFIG")
_STEERING_NAMES = frozenset({"HOME", "IFS", "SHELLOPTS", "BASHOPTS", "PS4", "UID", "EUID", "PPID", "BASHPID"})
_PERCENT = re.compile(r"%[0-9A-F]{2}")


class ApiKeyRefused(Exception):
    """The message is fixed text, never 1Password's own output."""


@dataclass(frozen=True)
class ApiKeyRequest:
    item: str
    env: str


def parse_request(raw: object, env_type: str) -> ApiKeyRequest | None:
    if raw is None:
        return None
    if not isinstance(raw, dict) or not isinstance(item := raw.get("item"), str) or not isinstance(env := raw.get("env"), str):
        raise ApiKeyRefused("api_key takes an item handle and an environment variable name: {item, env}.")
    _check_env_name(env)
    if env_type != "local" or hosted_scope() is not None:
        raise ApiKeyRefused("API keys work on the bot's own server only, not on this terminal backend.")
    return ApiKeyRequest(item, env)


def _check_env_name(name: str) -> None:
    if not _ENV_NAME.fullmatch(name):
        raise ApiKeyRefused(f"{name!r} is not an environment variable name. Use letters, digits and underscores.")
    refused = ApiKeyRefused(f"The variable {name} steers how the command or Hermes runs, so it cannot hold a key. "
                            "Use the name the service's tools read, such as SERVICE_API_KEY.")
    if name.upper().startswith(_STEERING_PREFIXES) or name.upper() in _STEERING_NAMES:
        raise refused
    try:
        validate_env_var_name_for_write(name.upper())
    except ValueError:
        raise refused from None


def _backend():
    from agent.vault_backends.base import _cfg, is_enabled  # health: allow PLC0415 -- the vault store costs ~30 ms at tool discovery; only a keyed call needs it
    from agent.vault_backends.onepassword import OnePasswordLoginBackend  # health: allow PLC0415 -- the vault store costs ~30 ms at tool discovery; only a keyed call needs it
    from agent.vault_backends.onepassword_connection import ConnectionSignIn, bot_may_use_connection, load  # health: allow PLC0415 -- the vault store costs ~30 ms at tool discovery; only a keyed call needs it

    if not bot_may_use_connection():
        raise ApiKeyRefused("The owner has not allowed this bot to use 1Password.")
    if (connection := load()) is None:
        raise ApiKeyRefused("1Password is not connected. The owner connects it in the app.")
    if connection.command_mode not in _MODES:
        raise ApiKeyRefused("The owner has API keys in commands turned off for 1Password.")
    if connection.rejected:
        raise ApiKeyRefused("1Password no longer accepts the saved token. The owner has to connect 1Password again.")
    if not is_enabled("onepassword"):
        raise ApiKeyRefused("1Password is turned off or its command line tool is missing on this server.")
    section = _cfg().get("onepassword")
    return OnePasswordLoginBackend(section if isinstance(section, dict) else {}, ConnectionSignIn(connection))


def command_keys_offered() -> bool:
    """Whether this bot's tools take ``api_key``. The runtime checks in ``_backend`` still decide every call."""
    from agent.vault_backends.base import VaultSourceError  # health: allow PLC0415 -- the vault store costs ~30 ms at tool discovery
    from agent.vault_backends.onepassword_connection import bot_may_use_connection, load  # health: allow PLC0415 -- the vault store costs ~30 ms at tool discovery

    if not bot_may_use_connection():
        return False
    try:
        connection = load()
    except (VaultSourceError, OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
        logger.warning("The 1Password connection could not be read, so api_key is not offered: %s", type(exc).__name__)
        return False
    return connection is not None and connection.command_mode in _MODES


def with_api_key(schema: dict[str, Any], note: str = "") -> dict[str, Any]:
    if not command_keys_offered():
        return schema
    field = {**API_KEY_SCHEMA, "description": API_KEY_SCHEMA["description"] + note}
    parameters = schema["parameters"]
    return {**schema, "parameters": {**parameters, "properties": {**parameters["properties"], "api_key": field}}}


def listed_api_keys() -> list[dict[str, str]]:
    try:
        backend = _backend()
    except ApiKeyRefused:
        return []
    return [{"handle": meta.id, "title": meta.label} for meta in backend.list_api_keys()]


def _allowed_by_owner(title: str, env: str, command: str) -> None:
    from agent.redact import redact_approval_display  # health: allow PLC0415 -- as the terminal tool: not loaded with this module
    from approval.prompt import request_elicitation_consent  # health: allow PLC0415 -- tests patch it at its source

    question = f"Use '{title}' from 1Password as {env} in: {command}"
    # Masking can swallow whole commands (``TOKEN=x;curl ...``) and a long one gets cut: the owner would approve blind.
    if (len(command) > _MAX_ASKED_CHARS or command.count("\n") >= _MAX_ASKED_LINES
            or redact_approval_display(question, force=True) != question):
        raise ApiKeyRefused(
            f"The owner approves each use of this key and must be able to read the command in full. Keep it under "
            f"{_MAX_ASKED_CHARS} characters and {_MAX_ASKED_LINES} lines, with no written-out secrets or hidden characters.")
    answer = request_elicitation_consent(
        question,
        "The command holds the real key and could send it out. The key never enters the conversation.",
        surface="vault-key", title="Use this API key?", question="Run it with this key?")
    if answer != "accept":
        raise ApiKeyRefused("The owner did not approve using this API key. Do not retry; ask them instead.")


def _read(request: ApiKeyRequest, command: str) -> tuple[str, str]:
    from agent.vault_backends.base import VaultSourceError  # health: allow PLC0415 -- the vault store costs ~30 ms at tool discovery; only a keyed call needs it

    try:
        backend = _backend()
        meta = next((m for m in backend.list_api_keys(refresh=False) if m.id == request.item), None)
        if meta is None:
            meta = next((m for m in backend.list_api_keys(refresh=True) if m.id == request.item), None)
        if meta is None:
            raise ApiKeyRefused("No 1Password item of type API Credential has that handle. "
                                "List them with browser_vault action=list.")
        if backend.command_mode == "ask":
            _allowed_by_owner(meta.label, request.env, command)
            backend = _backend()  # the owner may have turned it off while the question was open
        value = backend.resolve_api_key(request.item)
    except VaultSourceError as exc:
        raise ApiKeyRefused(str(exc)) from None
    except (OSError, RuntimeError, ValueError) as exc:
        logger.warning("1Password API key could not be read: %s", type(exc).__name__)
        raise ApiKeyRefused("1Password could not be read, so the command did not start.") from None
    if len(value) < _MIN_KEY_CHARS or "\0" in value:
        raise ApiKeyRefused(f"That key cannot be used: it has to be at least {_MIN_KEY_CHARS} characters of text.")
    return meta.label, value


def _hidden_forms(value: str) -> set[str]:
    forms = {value, value.replace("\n", "\r\n"), json.dumps(value)[1:-1]}
    for data in (value.encode(), value.encode() + b"\n"):  # ``echo`` adds the newline
        for encode in (base64.b64encode, base64.urlsafe_b64encode):
            text = encode(data).decode()
            for spelling in (text, text.rstrip("=")):
                forms.add(spelling)
                for width in (64, 76):  # ``base64`` and PEM wrap long values; a PTY ends lines with CRLF
                    lines = [spelling[i:i + width] for i in range(0, len(spelling), width)]
                    forms.update(("\n".join(lines), "\r\n".join(lines)))
    for encoded in (quote(value, safe=""), quote(value), quote_plus(value)):
        forms.update((encoded, _PERCENT.sub(lambda m: m[0].lower(), encoded)))
    return forms


def read_key(request: ApiKeyRequest | None, command: str) -> child_secret.Lent | None:
    if request is None:
        return None
    title, value = _read(request, command)
    for form in _hidden_forms(value):
        register_command_key_value(form)
    logger.info("1Password API key used: bot=%s item=%r", get_active_profile_name(), title)
    return child_secret.Lent(request.env, value)
