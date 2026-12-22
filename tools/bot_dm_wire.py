from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Literal, Optional

_DELIVERY_ID = r"[0-9a-f]{32,64}"
_HANDLE = r"[A-Za-z0-9_-]{1,64}"
_STAMP_RE = re.compile(rf"^Message from 🤖 (?P<name>.+?) \(@(?P<handle>{_HANDLE})(?:@(?P<conn>{_HANDLE}))?\): (?P<body>.*)$",
                       re.DOTALL)
_STAMP_HANDLE_RE = re.compile(r"^(Message from 🤖 .+? \(@)([A-Za-z0-9_-]+)(\): )", re.DOTALL)
_LEGACY_RE = re.compile(r"^\[Message from agent '(?P<name>[^']{1,64})'\]\s*(?P<body>.*)$", re.DOTALL)
_DELIVERY_KEY_RE = re.compile(rf"^(?:bot:)?(?P<id>{_DELIVERY_ID})(?P<retry>:retry)?$")
_DELIVERY_REQUEST_ID_RE = re.compile(rf"^bot:(?P<id>{_DELIVERY_ID})(?::retry)?$")
_RELAY_REPLY_RE = re.compile(r"^Reply from (?P<label>.+?):\n(?P<reply>.*?)\n?$", re.DOTALL)
_RELAY_FAILURE_RE = re.compile(r"^Delivery to (?P<label>.+?) failed(?: \[reason: (?P<reason>[a-z_]+)\])?: ", re.DOTALL)
_TARGET_LABEL_RE = re.compile(rf"^@(?P<handle>{_HANDLE})(?: on peer '(?P<peer>[a-z0-9][a-z0-9_-]{{0,63}})'| on (?P<conn>.+))?$",
                              re.DOTALL)
EMPTY_RELAY_REPLY = "(empty reply)"
_REPLY_WAKE_AUTHOR_PREFIX = "cron-reply:"
# A scheduled run sends at hop 1 (it starts the chain), so the turn its answer wakes runs at hop 2.
_REPLY_WAKE_HOP = 2
BOT_REPLY_RULE = (
    "Replying to a bot: write English only, progress lines included, a few terse factual lines: result, "
    "evidence (link or id), blocker. No greeting, no owner name, no honorific, no emoji, no chat tone, and no "
    "line to your owner: the bot reads this turn. Only a question card for your owner is in the owner's "
    "language. A message you compose for another bot follows the same rule."
)
BOT_REPLY_RULE_SUFFIX = "\n\n" + BOT_REPLY_RULE
# Stored messages and peers on an older version still end with this text.
_EARLIER_REPLY_RULE_SUFFIX = (
    "\n\nReplying to a bot: write English only, a few terse factual lines: result, evidence (link or id), "
    "blocker. No greeting, no owner name, no honorific, no emoji, no chat tone. The one line you write to "
    "your owner at the start of this turn stays in the owner's language; nothing else does. A message you "
    "compose for another bot follows the same rule."
)


@dataclass(frozen=True, slots=True)
class SenderStamp:
    display_name: str
    handle: str
    connection: Optional[str]
    body: str
    form: Literal["stamp", "legacy"]


@dataclass(frozen=True, slots=True)
class DeliveryKey:

    delivery_id: str

    @classmethod
    def parse(cls, raw: object) -> Optional[DeliveryKey]:
        match = _DELIVERY_KEY_RE.match(str(raw or "").strip())
        return cls(match["id"]) if match else None

    @classmethod
    def from_request_id(cls, raw: object) -> Optional[DeliveryKey]:
        match = _DELIVERY_REQUEST_ID_RE.match(str(raw or "").strip())
        return cls(match["id"]) if match else None

    @property
    def request_id(self) -> str:
        return f"bot:{self.delivery_id}"

    @property
    def retry_request_id(self) -> str:
        return f"bot:{self.delivery_id}:retry"


@dataclass(frozen=True, slots=True)
class TargetLabel:
    kind: Literal["local", "peer", "relay"]
    handle: str
    peer: Optional[str] = None
    connection: Optional[str] = None


@dataclass(frozen=True, slots=True)
class RelayOutcome:
    replied: bool
    reply: str
    reason: str


def without_reply_rule(text: str) -> str:
    return text.removesuffix(BOT_REPLY_RULE_SUFFIX).removesuffix(_EARLIER_REPLY_RULE_SUFFIX)


def reply_wake_author(job_id: str, title: str) -> dict:
    return {"id": f"{_REPLY_WAKE_AUTHOR_PREFIX}{job_id}", "name": f"scheduled job {title}", "is_bot": True,
            "hops": _REPLY_WAKE_HOP}


def is_reply_wake(author: object) -> bool:
    return isinstance(author, dict) and str(author.get("id") or "").startswith(_REPLY_WAKE_AUTHOR_PREFIX)


def format_sender_stamp(display_name: str, handle: str, body: str) -> str:
    return f"Message from 🤖 {display_name} (@{handle}): " + body


def restamp_sender(message: str, handle_form: str) -> Optional[str]:
    match = _STAMP_HANDLE_RE.match(message)
    if match is None:
        return None
    return f"{match.group(1)}{handle_form}{match.group(3)}{message[match.end():]}"


def split_sender_stamp(text: object) -> Optional[SenderStamp]:
    raw = str(text or "")
    if (match := _STAMP_RE.match(raw)) is not None:
        return SenderStamp(match["name"], match["handle"], match["conn"],
                           without_reply_rule(match["body"]), "stamp")
    if (match := _LEGACY_RE.match(raw)) is not None:
        return SenderStamp(match["name"], match["name"], None, match["body"], "legacy")
    return None


def format_peer_label(handle: str, peer_name: str) -> str:
    return f"@{handle} on peer '{peer_name}'"


def format_relay_label(handle: str, connection: str) -> str:
    return f"@{handle} on {connection}"


def parse_target_label(label: object) -> Optional[TargetLabel]:
    match = _TARGET_LABEL_RE.match(str(label or ""))
    if match is None:
        return None
    if match["peer"]:
        return TargetLabel("peer", match["handle"], peer=match["peer"])
    if match["conn"]:
        return TargetLabel("relay", match["handle"], connection=match["conn"])
    return TargetLabel("local", match["handle"])


def ack_entries(ack: object) -> list[dict]:
    if not isinstance(ack, dict):
        return []
    fan_out = ack.get("fan_out")
    if not isinstance(fan_out, list):
        return [ack]
    return [{"process_id": ack.get("process_id"), **entry} for entry in fan_out if isinstance(entry, dict)]


def ack_deliveries(content: object) -> list[tuple[str, Optional[str]]]:
    if not isinstance(content, str) or '"delivery_id"' not in content or len(content) >= 16384:
        return []
    try:
        ack = json.loads(content)
    except ValueError:
        return []
    found = []
    for entry in ack_entries(ack):
        key = DeliveryKey.parse(entry.get("delivery_id"))
        if key is None:
            continue
        process_id = entry.get("process_id")
        found.append((key.delivery_id, process_id if isinstance(process_id, str) and process_id else None))
    return found


def format_relay_reply(label: str, reply: Optional[str]) -> str:
    return f"Reply from {label}:\n{reply or EMPTY_RELAY_REPLY}"


def format_relay_failure(label: str, reason: Optional[str], error: str) -> str:
    code = str(reason or "").strip()
    tag = f" [reason: {code}]" if code else ""
    return f"Delivery to {label} failed{tag}: {error}"


def parse_relay_output(output: str) -> Optional[RelayOutcome]:
    if (match := _RELAY_REPLY_RE.match(output)) is not None:
        reply = match["reply"]
        return RelayOutcome(True, "" if reply == EMPTY_RELAY_REPLY else reply, "")
    if (match := _RELAY_FAILURE_RE.match(output)) is not None:
        return RelayOutcome(False, "", match["reason"] or "")
    return None


_REPORT_LABELS = (("Outcome", "outcome"), ("Status", "status"), ("Delivery id", "delivery_id"),
                  ("Target state", "target_state"), ("Reason", "reason"), ("Error", "error"), ("Detail", "detail"))


def parse_delivery_report(output: str) -> Optional[dict]:
    """A delivery runner's stdout receipt (settled reply or failure), else None. Looser than
    ``parse_live_output``: a refusal before admission has no delivery id."""
    try:
        payload = json.loads(output.strip())
    except ValueError:
        return None
    if not isinstance(payload, dict) or not any(key in payload for key in ("outcome", "status", "error", "reply")):
        return None
    return payload


def format_delivery_report(payload: dict, reply_limit: int) -> str:
    """The receipt as labelled plain lines, the reply last and whole up to ``reply_limit`` characters."""
    lines = [f"{label}: {value}" for label, key in _REPORT_LABELS if (value := str(payload.get(key) or "").strip())]
    reply = str(payload.get("reply") or "")
    if reply:
        cut = len(reply) - reply_limit
        lines.append("Reply:" if cut <= 0 else f"Reply (last {cut} characters cut):")
        lines.append(reply[:reply_limit])
    return "\n".join(lines)


def parse_live_output(output: str) -> Optional[dict]:
    try:
        payload = json.loads(output.strip())
    except ValueError:
        return None
    if not isinstance(payload, dict) or DeliveryKey.parse(payload.get("delivery_id")) is None:
        return None
    return payload if isinstance(payload.get("status"), str) else None
