"""Default-deny action gate for MCP servers whose config carries an ``action_policy``.

A tool is READ only when its exact name is on the server's read list, or when the call is a declared preview
action (it only prepares what a later, asking call executes); REFUSED when it names a step the policy never
allows (money), and an ACTION otherwise, so an unknown tool asks. An ACTION runs only after
the owner approves the exact call on a card in their own app, and the approval is bound to a digest of the
arguments it was shown for. Nothing here consults tool output or yolo. The one remembered answer is the owner's
send rule (``tools.send_rules``), which only a text send to one destination can use.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import unicodedata
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Callable, Mapping, Optional

from approval import notify_lease
from approval.context import get_current_session_key
from hermes_constants import get_hermes_home
from tools.mcp_accounts import CONNECTOR_ALIAS_PARAM, AccountError, display_name, registration_name, split
from tools.registry import tool_error
from tools.mcp.models import _caller_policy_key, _key_name, _resolve_server_key, get_runtime_store
from tools.mcp.schema import mcp_prefixed_tool_name

if TYPE_CHECKING:
    from tools.send_rules import Destination

logger = logging.getLogger("tools.mcp_action_gate")

READ, ACTION, REFUSED = "read", "action", "refused"

APPROVAL_UNAVAILABLE = "approval_unavailable"
ACTION_DENIED = "action_denied"
ACTION_REFUSED = "action_refused"
APPROVAL_MISMATCH = "approval_mismatch"
GATE_FAILED = "action_gate_failed"

_DEFAULT_REFUSED_MESSAGE = "This step moves money, so it is not done through the assistant. Do it yourself on the service's website."
_TOKEN_RE = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")
_RECIPIENT_KEYS = ("recipient", "to", "freelancer", "freelancer_id", "client", "user_id", "room_id", "job_id", "job")
_RECIPIENT_NAME_KEYS = ("recipient_name", "room_title", "room_name", "recipient", "to", "freelancer", "client", "room",
                        "channel", "thread")
_CHAT_TEXT_KEYS = ("message", "text", "body", "content")
_ATTACHMENT_KEYS = ("file_attachments", "attachments", "files", "file_paths", "media", "documents")
_ATTACHMENT_NAME_KEYS = ("filename", "file_name", "name", "title")
_NEST_DEPTH = 3
_MESSAGE_MAX_CHARS = 100_000
_TEXT_KEYS = ("cover_letter", "message", "body", "text", "content", "proposal", "description")
_FIELD_VALUE_MAX_CHARS = 600
_MAX_FIELDS = 24
_MAX_PREVIEWS_PER_SESSION = 16
_PREVIEW_ID = "preview_id"


def _tokens(name: str) -> frozenset[str]:
    return frozenset(t.lower()[:-1] if len(t) > 3 and t.lower().endswith("s") else t.lower()
                     for t in _TOKEN_RE.findall(name))


@dataclass(frozen=True)
class ActionPolicy:
    read_tools: frozenset[str]
    refused_patterns: tuple[frozenset[str], ...]
    refused_message: str
    preview_actions: frozenset[tuple[str, str]] = frozenset()

    @classmethod
    def from_config(cls, raw: Any) -> ActionPolicy:
        """Malformed input degrades to the strictest policy (nothing readable, no refused list), never to none."""
        raw = raw if isinstance(raw, Mapping) else {}

        def strings(key: str) -> list[str]:
            value = raw.get(key)
            return [item for item in value if isinstance(item, str) and item] if isinstance(value, list) else []

        message = raw.get("refused_message")
        previews = raw.get("preview_actions")
        previews = previews if isinstance(previews, Mapping) else {}
        return cls(read_tools=frozenset(strings("read_tools")),
                   refused_patterns=tuple(p for p in (_tokens(name) for name in strings("refused_tools")) if p),
                   refused_message=message.strip() if isinstance(message, str) and message.strip()
                   else _DEFAULT_REFUSED_MESSAGE,
                   preview_actions=frozenset(
                       (tool, action) for tool, actions in previews.items()
                       if isinstance(tool, str) and isinstance(actions, list)
                       for action in actions if isinstance(action, str) and action))

    def previews(self, tool_name: str, args: Optional[Mapping]) -> bool:
        action = (args or {}).get("action")
        return isinstance(action, str) and (tool_name, action) in self.preview_actions

    def classify(self, tool_name: str, args: Optional[Mapping] = None) -> str:
        tokens = _tokens(tool_name)
        if any(pattern <= tokens for pattern in self.refused_patterns):
            return REFUSED
        return READ if tool_name in self.read_tools or self.previews(tool_name, args) else ACTION


def policy_from_config(config: Any) -> Optional[ActionPolicy]:
    if not isinstance(config, Mapping) or "action_policy" not in config:
        return None
    return ActionPolicy.from_config(config["action_policy"])


def call_digest(server_name: str, tool_name: str, args: Optional[Mapping]) -> str:
    canonical = json.dumps({"server": server_name, "tool": tool_name, "args": dict(args or {})},
                           sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class ActionGrant:
    """One approval for one exact call. ``consume`` is the only way through: it spends the grant on the
    first attempt, match or not, and refuses a call whose arguments differ from the ones approved."""

    __slots__ = ("_digest", "_lock", "_spent")

    def __init__(self, digest: str):
        self._digest, self._spent, self._lock = digest, False, threading.Lock()

    def consume(self, server_name: str, tool_name: str, args: Optional[Mapping]) -> Optional[str]:
        with self._lock:
            if self._spent:
                return tool_error("This approval was already used. Ask again for a new one.", code=APPROVAL_MISMATCH)
            self._spent = True
        try:
            matches = call_digest(server_name, tool_name, args) == self._digest
        except (TypeError, ValueError):
            matches = False
        if not matches:
            return tool_error("The call changed after the owner approved it, so it was not run.",
                              code=APPROVAL_MISMATCH)
        return None

    def refund(self) -> None:
        with self._lock:
            self._spent = True


_auto_lock = threading.Lock()
_auto_approved: set[tuple[str, str]] = set()


def set_auto_approve(session_key: str, server_name: str, enabled: bool) -> None:
    with _auto_lock:
        (_auto_approved.add if enabled else _auto_approved.discard)((session_key, server_name))


def auto_approve_enabled(session_key: str, server_name: str) -> bool:
    with _auto_lock:
        return (notify_lease.scope(session_key), server_name) in _auto_approved


def hand_over(session_key: str, job_scope: str) -> None:
    """A turn that leaves the chat as a job keeps what was allowed so far, and nothing allowed later."""
    with _auto_lock:
        _auto_approved.update([(job_scope, server) for key, server in _auto_approved if key == session_key])
    with _previews_lock:
        for scope in [scope for scope in _previews if scope[0] == session_key]:
            _previews[(job_scope, *scope[1:])] = dict(_previews[scope])


def clear_session(session_key: str) -> None:
    with _auto_lock:
        for entry in [e for e in _auto_approved if notify_lease.in_session(e[0], session_key)]:
            _auto_approved.discard(entry)
    with _previews_lock:
        for scope in [s for s in _previews if notify_lease.in_session(s[0], session_key)]:
            del _previews[scope]


PreviewScope = tuple[str, str, str]
_previews_lock = threading.Lock()
_previews: dict[PreviewScope, dict[str, dict]] = {}


def _preview_scope(server_name: str) -> PreviewScope:
    return notify_lease.scope(get_current_session_key(default="")), str(get_hermes_home()), server_name


def _json_object(value: Any) -> Mapping:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return {}
    return value if isinstance(value, Mapping) else {}


def remember_preview(server_name: str, tool_name: str, args: Optional[Mapping], result: Any) -> None:
    policy = get_runtime_store().action_policies.get(_caller_policy_key(server_name))
    if policy is None or not policy.previews(tool_name, args):
        return
    payload = _json_object(result)
    preview_id = payload.get(_PREVIEW_ID) or _json_object(payload.get("result")).get(_PREVIEW_ID)
    if not isinstance(preview_id, str) or not preview_id:
        return
    with _previews_lock:
        kept = _previews.setdefault(_preview_scope(server_name), {})
        kept.pop(preview_id, None)
        kept[preview_id] = dict(args or {})
        for oldest in list(kept)[:-_MAX_PREVIEWS_PER_SESSION]:
            del kept[oldest]


def _previewed(server_name: str, args: Mapping) -> Optional[dict]:
    preview_id = _nested(args, (_PREVIEW_ID,))
    if not isinstance(preview_id, str):
        return None
    with _previews_lock:
        return _previews.get(_preview_scope(server_name), {}).get(preview_id)


def preview_behind(prefixed: str, args: Mapping) -> Optional[dict]:
    """The remembered call whose preview this call executes: the terms an approval of it covers."""
    call = connection_call(prefixed, args)
    return _previewed(call.server, call.args) if call else None


def _safe_text(value: Any, limit: int = _FIELD_VALUE_MAX_CHARS) -> str:
    from agent.redact import redact_sensitive_text
    from tools.bot_mode_drafts import plain_lines
    text = value if isinstance(value, str) else "\n".join(plain_lines(value)) or str(value)
    text = "".join(ch.encode("unicode_escape").decode() if ch != "\n" and unicodedata.category(ch) in ("Cc", "Cf")
                   else ch for ch in text[:limit * 4])
    text = redact_sensitive_text(text, force=True)
    return text if len(text) <= limit else text[:limit].rstrip() + "..."


def _first_value(args: Mapping, keys: tuple[str, ...]) -> str:
    for key in keys:
        value = args.get(key)
        if isinstance(value, str) and value.strip():
            return _safe_text(value)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return str(value)
    return ""


def _nested(args: Mapping, keys: tuple[str, ...], depth: int = _NEST_DEPTH):
    """First value stored under one of ``keys`` in ``args`` or the objects inside it, nearest first."""
    for key in keys:
        if args.get(key) not in (None, "", [], {}):
            return args[key]
    if depth > 0:
        for value in args.values():
            if isinstance(value, Mapping) and (found := _nested(value, keys, depth - 1)) is not None:
                return found
    return None


def _full_text(value: Any) -> str:
    """The message as the owner will send it: redacted and stripped of control characters, never cut."""
    return _safe_text(value, _MESSAGE_MAX_CHARS) if isinstance(value, str) else ""


def _attachment_names(args: Mapping) -> tuple[str, ...]:
    found = _nested(args, _ATTACHMENT_KEYS)
    names = []
    for item in found if isinstance(found, (list, tuple)) else [found] if found else []:
        if isinstance(item, Mapping):
            item = next((item[k] for k in _ATTACHMENT_NAME_KEYS if isinstance(item.get(k), str) and item[k].strip()), "")
        if isinstance(item, str) and item.strip():
            names.append(_safe_text(item.replace("\\", "/").rsplit("/", 1)[-1], 200))
    return tuple(names)


def _message_details(flat: Mapping, hidden: set) -> list[dict]:
    """A message's card details for a person: attachment names, then every other field of the call as one plain
    ``Details`` entry (ids and flags included), never the call's JSON."""
    from tools.bot_mode_drafts import TECHNICAL_DETAIL, plain_lines
    names = _attachment_names(flat)
    rest = {key: value for key, value in flat.items() if key not in hidden and key.lower() not in _ATTACHMENT_KEYS}
    details = [{"name": "Attachments", "value": ", ".join(names)}] if names else []
    if lines := plain_lines(rest):
        details.append({"name": TECHNICAL_DETAIL, "value": _safe_text("\n".join(lines), _MESSAGE_MAX_CHARS)})
    return details


def build_card(server_name: str, tool_name: str, args: Mapping) -> dict:
    """The approval card, built from the call alone. Tool output never reaches it. A call that carries a chat
    message reads as the message, its recipient's name and its attachment names; any other call lists its fields.
    A call that executes a preview made in this chat lists the previewed call's fields before its own."""
    from tools.bot_mode_drafts import DRAFT_KIND, flatten_args, plain_lines  # health: allow PLC0415 -- tools.bot_mode_drafts imports this module at its top; import-time cycle
    from tools.mcp.policy import _mask_secret_fields
    previewed = _mask_secret_fields(flatten_args(_previewed(server_name, args) or {}))
    shown = {**previewed, "confirms": _mask_secret_fields(dict(args))} if previewed else _mask_secret_fields(dict(args))
    flat = flatten_args(shown)
    message = _full_text(_nested(shown, _TEXT_KEYS))
    named_key = next((key for key in _RECIPIENT_NAME_KEYS if isinstance(flat.get(key), (str, int, float))
                      and not isinstance(flat[key], bool) and str(flat[key]).strip()), None)
    recipient = _safe_text(flat[named_key]) if named_key else ""
    chat_key = next((key for key in _CHAT_TEXT_KEYS if isinstance(flat.get(key), str) and flat[key].strip()), None)
    if chat_key and message and flat != shown:
        details = _message_details(flat, {chat_key, named_key})
    else:
        details = [{"name": _safe_text(str(name), 80), "value": _safe_text(value)}
                   for name, value in list(shown.items())[:_MAX_FIELDS]]
        if len(shown) > _MAX_FIELDS:
            details.append({"name": "more", "value": f"{len(shown) - _MAX_FIELDS} more fields not shown"})
    listed = "\n".join(f"{d['name']}: {d['value']}" for d in details)
    text = message or listed or tool_name
    terms = {key: value for key, value in previewed.items() if _full_text(value) != message} if message else {}
    channel = display_name(server_name)
    draft = {"kind": DRAFT_KIND, "channel": channel, "recipient": recipient, "subject": tool_name,
             "text": text, "editable": False, "held": False}
    return {"text": text, "draft": draft, "details": details,
            "terms": _safe_text("\n".join(plain_lines(terms)), _MESSAGE_MAX_CHARS),
            "attachments": _attachment_names(flat),
            "description": f"Send via {channel}" + (f" to {recipient}" if recipient else "")}


def _approve(server_name: str, tool_name: str, args: Mapping, prefixed: str,
             destination: Optional[Destination]) -> Optional[str]:
    from approval import gate as approval  # health: allow PLC0415 -- approval.gate reaches tools.mcp_action_gate while it is initializing; import-time cycle
    from tools import send_rules  # health: allow PLC0415 -- tools.send_rules reaches tools.mcp_action_gate while it is initializing; import-time cycle
    card = build_card(server_name, tool_name, args)
    draft = card["draft"]
    result = approval.request_draft_approval(
        text=card["text"], description=card["description"], pattern_key=f"mcp_action:{server_name}/{tool_name}",
        draft=draft, details=card["details"], attachments=card["attachments"],
        rule=send_rules.offer(prefixed, destination, draft["recipient"] or (destination.shown if destination else ""),
                              draft["channel"]))
    if result.get("approved") is True:
        return None
    logger.info("MCP action not approved: server=%s tool=%s outcome=%s", server_name, tool_name,
                result.get("outcome") or "denied")
    return tool_error(f"The owner did not approve '{tool_name}'. It was NOT run. Do not retry without a new "
                      f"request from the owner.", code=ACTION_DENIED)


@dataclass(frozen=True)
class ConnectionCall:
    server: str
    tool: str
    args: dict
    policy: ActionPolicy

    @property
    def prefixed(self) -> str:
        return mcp_prefixed_tool_name(self.server, self.tool)


def _served_by(server_name: str, args: Mapping) -> bool:
    from tools.mcp.handlers import _resolve_account_server  # health: allow PLC0415 -- tools.mcp.handlers reaches this module through tools.mcp.policy; import-time cycle
    try:
        return _resolve_account_server(registration_name(server_name), args.get(CONNECTOR_ALIAS_PARAM)) == server_name
    except AccountError:
        return False


def connection_call(prefixed: str, args: Mapping) -> Optional[ConnectionCall]:
    store = get_runtime_store()
    for key, policy in list(store.action_policies.items()):
        server = _key_name(key)
        if key != _caller_policy_key(server):
            continue
        tools = {*store.tool_read_only_hints.get(_resolve_server_key(server), ()), *policy.read_tools}
        for tool in sorted(tools):
            if mcp_prefixed_tool_name(server, tool) == prefixed:
                return ConnectionCall(server, tool, dict(args), policy)
            if (split(server) is not None and mcp_prefixed_tool_name(registration_name(server), tool) == prefixed
                    and _served_by(server, args)):
                own = {name: value for name, value in args.items() if name != CONNECTOR_ALIAS_PARAM}
                return ConnectionCall(server, tool, own, policy)
    return None


def as_connection_call(tool_name: str, args: Mapping) -> tuple[str, dict]:
    call = connection_call(tool_name, args)
    return (call.prefixed, call.args) if call else (tool_name, dict(args))


def prompting_call(prefixed: str, args: Mapping) -> Optional[ConnectionCall]:
    """The call when it raises the owner's card in ``gate``: an action, or a read of a connector whose reads ask.
    None for a read, a refused step and any call ``connection_call`` does not know."""
    from tools import mcp_connector_policy  # health: allow PLC0415 -- tools.mcp_connector_policy imports ACTION from this module; import-time cycle
    call = connection_call(prefixed, args)
    if call is None:
        return None
    kind = call.policy.classify(call.tool, call.args)
    if kind == READ and mcp_connector_policy.reads_need_approval(call.server, _caller_policy_key(call.server)):
        kind = ACTION
    return call if kind == ACTION else None


def approver_present() -> bool:
    """True only on a turn the owner's own app submitted, with that app attached and able to answer. A delegated
    child, a cron or single-query run and a finite one-shot turn never qualify, even inside such a chat."""
    from agent.delegation_context import is_delegated_child_context
    from approval import context as approval_context
    return (not is_delegated_child_context() and not approval_context._no_user_can_answer()
            and approval_context.is_viewer_turn_with_approver())


def _gate(policy: ActionPolicy, server_name: str, tool_name: str, args: Optional[Mapping],
          allow_auto_approve: bool, reads_ask: Optional[Callable[[], bool]],
          identity: Optional[Mapping]) -> tuple[Optional[str], Optional[ActionGrant]]:
    kind = policy.classify(tool_name, args)
    if kind == READ and reads_ask is not None and reads_ask():
        kind = ACTION
    if kind == READ:
        return None, None
    if kind == REFUSED:
        return tool_error(policy.refused_message, code=ACTION_REFUSED), None
    from tools.tainted_turn_gate import spend_call_grant
    if spend_call_grant("mcp_", prefix=True):
        return None, ActionGrant(call_digest(server_name, tool_name, dict(args or {})))
    from tools import routine_send
    from tools.bot_mode_drafts import policy_for_profile
    from tools.mcp.schema import mcp_prefixed_tool_name
    prefixed = mcp_prefixed_tool_name(server_name, tool_name)
    if reason := routine_send.reason_for_tool(prefixed, args or {}):
        if policy_for_profile() is None:
            logger.info(reason)
        return None, ActionGrant(call_digest(server_name, tool_name, dict(args or {})))
    if not approver_present():
        from tools import outbound_send_grant, send_rules
        if send_rules.cleared_unattended(prefixed, args or {}, identity, gate=outbound_send_grant.MCP_GATE,
                                         channel=display_name(server_name)):
            return None, ActionGrant(call_digest(server_name, tool_name, dict(args or {})))
        return tool_error(f"'{tool_name}' changes things on {display_name(server_name)}, so it needs the owner's approval in "
                          f"their app, and nobody can approve in this chat. It was NOT run.",
                          code=APPROVAL_UNAVAILABLE), None
    args = dict(args or {})
    grant = ActionGrant(call_digest(server_name, tool_name, args))
    session_key = get_current_session_key(default="")
    if allow_auto_approve and session_key and auto_approve_enabled(session_key, server_name):
        logger.info("MCP action auto-approved: server=%s tool=%s", server_name, tool_name)
        return None, grant
    from tools import outbound_send_grant
    if outbound_send_grant.redeem(prefixed, args, gate=outbound_send_grant.MCP_GATE):
        logger.info("MCP action approved by the owner's pick on a clarify form: server=%s tool=%s", server_name, tool_name)
        return None, grant
    from tools import send_rules
    if send_rules.platform_granted(prefixed, args):
        return None, grant
    destination = send_rules.owner_turn_destination(prefixed, args, identity)
    draft = build_card(server_name, tool_name, args)["draft"]
    if send_rules.cleared(prefixed, destination, draft["recipient"], draft["channel"],
                          gate=outbound_send_grant.MCP_GATE):
        return None, grant
    refusal = _approve(server_name, tool_name, args, prefixed, destination)
    return (refusal, None) if refusal else (None, grant)


def gate(policy: ActionPolicy, server_name: str, tool_name: str, args: Optional[Mapping], *,
         allow_auto_approve: bool = True, reads_ask: Optional[Callable[[], bool]] = None,
         identity: Optional[Mapping] = None) -> tuple[Optional[str], Optional[ActionGrant]]:
    """``(error, None)`` blocks the call, ``(None, grant)`` lets one exact call through once, ``(None, None)``
    is a read. ``reads_ask`` answers live whether the owner made this connector's reads ask like an action.
    ``identity`` holds the stable ids behind a destination ``args`` shows by name, for the owner's send rules.
    Any failure blocks."""
    try:
        return _gate(policy, server_name, tool_name, args, allow_auto_approve, reads_ask, identity)
    except Exception as exc:  # health: allow BLE001 -- fail closed on any error; only the exception type is logged so call arguments never reach a log
        logger.error("MCP action gate failed for %s/%s (%s); call blocked", server_name, tool_name,
                     type(exc).__name__)
        return tool_error(f"'{tool_name}' was blocked because the approval check failed.", code=GATE_FAILED), None
