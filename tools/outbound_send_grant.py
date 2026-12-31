"""One owner pick approves one exact call that would ask the owner, once.

A clarify question may carry ``send`` (the exact call the bot will make and the option that sends it). When the
owner submits that option on the form that showed the call, ``tools.clarify_tool`` issues a grant here; the gates
that would ask a second time (``tools.bot_mode_drafts``, ``tools.mcp_action_gate``, ``tools.tainted_turn_gate``)
redeem it when the real call has the same tool and the same arguments. The model cannot issue one: only the
clarify callback's reply does. A grant from a turn a person opened belongs to the session and bot that asked, not to
the turn, so it survives the turn that carries the owner's answer; one from any other turn (a background result) ends
with that turn (``_bound_turn``). Every grant expires and is spent by the first redeem.
An outbound message matches after ``normalise``, and a call that differs only in fields that name neither the
recipient, the text, the subject nor an attachment redeems too: that call is the one the owner confirmed.
A tool whose name carries a send word passes both gates, so the first gate's spend leaves a short-lived pass for
the other gate of that same call. Any other gated call is an ``exact`` grant: the tool name and the canonical JSON
of the arguments must match to the byte (key order aside), and only their hash is kept. The hash covers the call
behind a ``preview_id`` too, so terms previewed again under the same id are not the ones the owner picked.
A turn no viewer submitted (a background result) redeems only a ``live`` grant (``redeem_live``): the pick came from
an attached viewer that may approve, in this same turn, for exactly this call.
Every call is compared under the connection that serves it (``mcp_action_gate.as_connection_call``): the bot calls
an app by its own name, the MCP gate runs under one account of it, and a grant never moves to another account.
The digest and one-shot spend are ``tools.tainted_turn_gate.CallGrant``.
"""

from __future__ import annotations

import hashlib
import logging
import threading
import time
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any, Optional

from agent.reply_delivery import reply_admission
from approval import notify_lease
from gateway.session_context import current_turn_event
from tools import mcp_action_gate, tainted_turn_gate
from tools.mcp_action_gate import preview_behind
from tools.tainted_turn_gate import CallGrant

logger = logging.getLogger(__name__)

GRANT_TTL_SECONDS = 300
GATE_PASS_TTL_SECONDS = 30
MAX_GRANTS_PER_SESSION = 16
DRAFT_GATE, MCP_GATE, OWNER_CALL_GATE = "draft", "mcp", "owner_call"

_NESTED_KEYS = ("params",)
_ADDRESS_KEYS = frozenset({
    "to", "cc", "bcc", "recipient", "recipients", "recipient_email", "recipient_name", "email", "channel",
    "channel_id", "chat_id", "target", "user", "user_id", "room", "room_id", "room_title", "room_name", "thread",
    "thread_id", "conversation_id", "freelancer", "freelancer_id", "client", "job_id"})
_COPY_KEYS = frozenset({"subject", "title", "attachment", "attachments", "file", "files", "file_path", "file_paths",
                        "file_attachments", "media", "media_files", "image", "images", "document", "documents"})
_BODY_KEYS = ("message", "text", "body", "content", "markdown_text", "html_body", "plain_text", "html")
_DEPTH = 3
_DROPPED = object()


@dataclass(frozen=True)
class _Entry:
    grant: CallGrant
    tool: str
    args: dict
    signature: Optional[tuple]
    call_id: str
    expires: float
    exact: bool = False
    live_turn: Optional[str] = None
    bound_turn: Optional[str] = None


@dataclass(frozen=True)
class _Call:
    tool: str
    flat: dict
    signature: Optional[tuple]
    given_tool: str
    given: dict


Scope = tuple[str, str]
_lock = threading.Lock()
_entries: dict[Scope, list[_Entry]] = {}
_gate_passes: dict[Scope, list[_Entry]] = {}


def _clean(value: Any) -> Any:
    if value is None:
        return _DROPPED
    if isinstance(value, str):
        text = unicodedata.normalize("NFC", value).replace("\r\n", "\n").replace("\r", "\n").replace("\\n", "\n")
        text = "\n".join(line.rstrip() for line in text.split("\n")).strip()
        return text or _DROPPED
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else value
    if isinstance(value, Mapping):
        cleaned = {str(k).strip(): v for k, v in ((k, _clean(v)) for k, v in value.items()) if v is not _DROPPED}
        return cleaned or _DROPPED
    if isinstance(value, (list, tuple)):
        items = [v for v in map(_clean, value) if v is not _DROPPED]
        return items or _DROPPED
    return value


def normalise(tool_name: str, args: Optional[Mapping]) -> tuple[str, dict]:
    """The one form of a send call both the form's side and the gates' side are compared in: lowercase tool
    name, ``params`` merged into the top level, keys and values trimmed, empty values and ``None`` dropped, ids as
    text, line breaks as real ``\\n``."""
    cleaned = _clean(dict(args or {}))
    flat = {} if cleaned is _DROPPED else dict(cleaned)
    for key in _NESTED_KEYS:
        nested = flat.pop(key, None)
        if isinstance(nested, dict):
            flat = {**nested, **flat}
        elif nested is not None:
            flat[key] = nested
    return str(tool_name or "").strip().lower(), flat


def _collect(value: Any, keys: frozenset, depth: int = _DEPTH) -> list:
    found = []
    if isinstance(value, Mapping):
        for key, item in value.items():
            if str(key).lower() in keys:
                found.append((str(key).lower(), item))
            elif depth > 0:
                found += _collect(item, keys, depth - 1)
    return found


def _body_of(args: Mapping) -> Optional[str]:
    for key in _BODY_KEYS:
        if isinstance(args.get(key), str):
            return args[key]
    for item in args.values():
        if isinstance(item, Mapping) and (body := _body_of(item)) is not None:
            return body
    return None


def _signature(tool: str, args: Mapping) -> Optional[tuple]:
    body, address = _body_of(args), _collect(args, _ADDRESS_KEYS)
    if body is None or not address:
        return None
    pairs = lambda found: tuple(sorted((key, repr(value)) for key, value in found))
    return tool, body, pairs(address), pairs(_collect(args, _COPY_KEYS))


def _fingerprint(session_key: str) -> str:
    return hashlib.sha256(session_key.encode("utf-8")).hexdigest()[:10]


def _identity() -> tuple[Scope, str]:
    from hermes_constants import get_hermes_home
    from approval.context import get_current_session_key, get_current_tool_call_id
    return (notify_lease.scope(get_current_session_key()), str(get_hermes_home())), get_current_tool_call_id()


def _bound_turn() -> Optional[str]:
    from gateway.session_ingress import viewer_turn  # health: allow PLC0415 -- the whole gateway admission path, loaded only once a pick is granted
    event = current_turn_event()
    typed = viewer_turn.get() is not None or (event is not None and not event.internal)
    return None if typed else reply_admission.get()


def _of_this_turn(entry: _Entry) -> bool:
    return entry.bound_turn is None or entry.bound_turn == reply_admission.get()


def _log(event: str, tool: str, scope: Scope, **fields: str) -> None:
    extras = "".join(f" {name}={value}" for name, value in fields.items() if value)
    logger.warning("send_grant %s tool=%s session=%s%s", event, tool, _fingerprint(scope[0]), extras)


def _call_of(tool_name: str, args: Mapping) -> _Call:
    served_tool, served_args = mcp_action_gate.as_connection_call(str(tool_name), args or {})
    tool, flat = normalise(served_tool, served_args)
    given = {"args": served_args, "previewed": preview_behind(served_tool, served_args)}
    return _Call(tool, flat, _signature(tool, flat), served_tool, given)


def _fits(entry: _Entry, call: _Call) -> bool:
    return entry.grant.fits(call.given_tool, call.given) if entry.exact else entry.grant.fits(call.tool, call.flat)


def issue(tool_name: str, args: Mapping, *, exact: bool = False, live: bool = False) -> None:
    """Grant one call. ``exact`` keeps neither the arguments nor a message signature, only their hash, and matches
    nothing but the same tool name and the same arguments."""
    scope, call_id = _identity()
    now = time.monotonic()
    call = _call_of(tool_name, args)
    if exact:
        entry = _Entry(CallGrant(call.given_tool, call.given), call.given_tool, {}, None, call_id,
                       now + GRANT_TTL_SECONDS, exact=True)
    else:
        entry = _Entry(CallGrant(call.tool, call.flat), call.tool, call.flat, call.signature, call_id,
                       now + GRANT_TTL_SECONDS)
    entry = replace(entry, bound_turn=_bound_turn(), live_turn=reply_admission.get() if live else None)
    with _lock:
        kept = [e for e in _entries.get(scope, []) if e.expires + GRANT_TTL_SECONDS > now]
        _entries[scope] = [*kept, entry][-MAX_GRANTS_PER_SESSION:]
    _log("issued", entry.tool, scope, call=call_id)


def answered_on_draft_card(tool_name: str, args: Mapping) -> None:
    scope, call_id = _identity()
    now = time.monotonic()
    call = _call_of(tool_name, args)
    entry = _Entry(CallGrant(call.tool, call.flat), call.tool, call.flat, call.signature, call_id,
                   now + GATE_PASS_TTL_SECONDS, bound_turn=_bound_turn())
    with _lock:
        live = [e for e in _gate_passes.get(scope, []) if e.expires > now]
        _gate_passes[scope] = [*live, entry][-MAX_GRANTS_PER_SESSION:]


def _spend(candidates: list[_Entry], call: _Call) -> Optional[_Entry]:
    def spent(entry: _Entry) -> bool:
        return (entry.grant.spend(call.given_tool, call.given) if entry.exact
                else entry.grant.spend(call.tool, call.flat))
    exact = next((e for e in candidates if spent(e)), None)
    if exact is not None:
        return exact
    return next((e for e in candidates if call.signature is not None and e.signature == call.signature
                 and e.grant.spend(e.tool, e.args)), None)


def _miss_reason(scope: Scope, call: _Call, now: float) -> str:
    same = lambda entries: any(_fits(e, call) for e in entries)
    mine = _entries.get(scope, [])
    if same(e for e in mine if e.expires > now):
        return "digest_mismatch"
    if same(e for e in mine if e.expires <= now):
        return "expired"
    if any(same(entries) for key, entries in _entries.items() if key != scope):
        return "other_session"
    return "digest_mismatch" if any(e.expires > now for e in mine) else "no_grant"


def holds(tool_name: str, args: Mapping) -> bool:
    """Whether ``redeem`` would find a grant for this call; nothing is spent."""
    scope, _ = _identity()
    now = time.monotonic()
    call = _call_of(tool_name, args)
    with _lock:
        return any(e.expires > now and _of_this_turn(e) and (_fits(e, call) or (call.signature is not None and e.signature == call.signature))
                   for e in _entries.get(scope, []))


def redeem_live(tool_name: str, args: Mapping, *, gate: str) -> bool:
    """``redeem`` for a turn no viewer submitted: only this turn's own live pick, and only the call it showed."""
    turn = reply_admission.get()
    return turn is not None and _redeem(tool_name, args, gate, turn)


def redeem(tool_name: str, args: Mapping, *, gate: str = DRAFT_GATE) -> bool:
    return _redeem(tool_name, args, gate, None)


def _redeem(tool_name: str, args: Mapping, gate: str, live_turn: Optional[str]) -> bool:
    scope, _ = _identity()
    now = time.monotonic()
    call = _call_of(tool_name, args)

    def usable(entries: list[_Entry]) -> list[_Entry]:
        mine = [e for e in entries if _of_this_turn(e)]
        return mine if live_turn is None else [e for e in mine if e.live_turn == live_turn and _fits(e, call)]
    with _lock:
        passes = [e for e in _gate_passes.get(scope, []) if e.expires > now]
        used = _spend(usable(passes), call) if gate == MCP_GATE else None
        if used is not None:
            passes.remove(used)
        live = [e for e in _entries.get(scope, []) if e.expires > now]
        if used is None:
            used = _spend(usable(live), call)
            if used is not None:
                if gate == DRAFT_GATE and not used.exact:
                    passes.append(_Entry(CallGrant(call.tool, used.args), used.tool, used.args, used.signature,
                                         used.call_id, now + GATE_PASS_TTL_SECONDS, live_turn=used.live_turn,
                                         bound_turn=used.bound_turn))
                _entries[scope] = [e for e in _entries.get(scope, []) if e is not used]
        reason = "" if used is not None else _miss_reason(scope, call, now)
        _gate_passes[scope] = passes
        if not passes:
            _gate_passes.pop(scope, None)
        if not _entries.get(scope):
            _entries.pop(scope, None)
    if used is None:
        _log("miss", call.tool, scope, gate=gate, reason=reason)
    else:
        _log("redeemed", call.tool, scope, gate=gate, call=used.call_id)
    return used is not None


def gated_card(tool_name: str, args: Mapping) -> Optional[dict]:
    """The card a gate other than the outbound draft gate would put to the owner for this call, or None when none
    would: a call that never asks has nothing to pre-approve."""
    if (call := mcp_action_gate.prompting_call(tool_name, args)) is not None:
        return mcp_action_gate.build_card(call.server, call.tool, call.args)
    if tainted_turn_gate.owner_call_asks(tool_name):
        return mcp_action_gate.build_card(tainted_turn_gate.GATE_SERVER, tool_name, args)
    return None


def clear_session(session_key: str) -> None:
    with _lock:
        for ledger in (_entries, _gate_passes):
            for scope in [scope for scope in ledger if notify_lease.in_session(scope[0], session_key)]:
                del ledger[scope]


def hand_over(session_key: str, job_scope: str) -> None:
    """The chat's open grants came from the turn that now runs as a job: they go with it."""
    with _lock:
        for ledger in (_entries, _gate_passes):
            for scope in [scope for scope in ledger if scope[0] == session_key]:
                ledger[job_scope, scope[1]] = ledger.pop(scope)
