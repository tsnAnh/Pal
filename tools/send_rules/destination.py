from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Optional

from gateway.outbound.targets import _parse_target_ref
from tools import routine_send
from tools.bot_mode_drafts import _carries_secret, flatten_args

_LIST_SEPARATORS = (",", ";")
_HANDLE_OR_ID = re.compile(
    r"[#@!][^\s#@!]\S*|[^\s@]+@[^\s@]+\.[^\s@]+|[+-]?\d{6,}|(?=[A-Z]*\d)[A-Z][A-Z0-9]{7,}")
_EVERYONE = frozenset({"all", "channel", "everyone", "here"})
_PLACE_IDS = ("channel_id",)


@dataclass(frozen=True)
class Destination:
    signature: str
    shown: str
    platform: str
    places: frozenset[str]
    thread: str
    call_digest: str
    known_as: frozenset[str] = frozenset()


def _exact_address(value: Any) -> Optional[str]:
    if isinstance(value, list):
        return _exact_address(value[0]) if len(value) == 1 else None
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        return None
    text = str(value).strip()
    if not text.isprintable() or unicodedata.normalize("NFKC", text) != text:
        return None
    return None if any(separator in text for separator in _LIST_SEPARATORS) else text


def _cannot_come_to_mean_another(tool_name: str, platform: str, place: str) -> bool:
    """A bare name resolved at send time can come to mean somebody else; ``send_message`` even prefix-matches one."""
    if tool_name == "send_message":
        return _parse_target_ref(platform, place)[2]
    return _HANDLE_OR_ID.fullmatch(place) is not None and place.lstrip("#@!").casefold() not in _EVERYONE


def _send_to_one_place(tool_name: str, args: Mapping) -> Optional[tuple[routine_send.SendCall, str, dict]]:
    call = routine_send.send_call(tool_name, dict(args))
    if call is None:
        return None
    places = set().union(*call.destinations)
    if len(places) != 1 or not all(places):
        return None
    flat = flatten_args(dict(args))
    if flat.get("action", "send") != "send":
        return None
    return call, places.pop(), flat


def _plain_send(tool_name: str, args: Mapping) -> Optional[tuple[routine_send.SendCall, str, dict]]:
    """A text-only send to one place: no secret in the text, no attachment, no action but send."""
    sent = _send_to_one_place(tool_name, args)
    if sent is None or _carries_secret(*sent[0].texts) or any(routine_send.is_attachment_arg(key) for key in sent[2]):
        return None
    return sent


def platform_of_send(tool_name: str, args: Mapping) -> Optional[str]:
    sent = _send_to_one_place(tool_name, args)
    return sent[0].platform if sent else None


def destination_of(tool_name: str, args: Mapping, identity: Optional[Mapping] = None) -> Optional[Destination]:
    """Fails closed on a field nobody classified: it could add a recipient or switch the account. ``identity``
    holds the stable ids behind a destination shown by a reusable name: they alone name the place, so renaming the
    channel or spelling it by its id reaches the same rule."""
    plain = _plain_send(tool_name, args)
    if plain is None:
        return None
    call, place, flat = plain
    if identity is None and not _cannot_come_to_mean_another(tool_name, call.platform, place):
        return None
    pinned = any((identity or {}).get(key) for key in _PLACE_IDS)
    address = {key: _exact_address(value) for key, value in flat.items()
               if not routine_send.is_text_arg(key) and not (pinned and routine_send.is_destination_arg(key))
               and value not in (None, "", [])}
    if None in address.values():
        return None
    signature = json.dumps({"address": address, "identity": dict(identity or {})}, sort_keys=True,
                           ensure_ascii=False, separators=(",", ":"))
    shown = address["target"] if tool_name == "send_message" else place
    digest = hashlib.sha256(json.dumps(flat, sort_keys=True, default=repr).encode()).hexdigest()
    known_as = frozenset(filter(None, (shown, str((identity or {}).get("channel_id", "")))))
    return Destination(signature, shown, call.platform, frozenset({place}), call.thread, digest, known_as)
