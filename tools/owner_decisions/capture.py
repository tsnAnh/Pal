from __future__ import annotations

import hashlib
import logging
import re
import unicodedata
import uuid
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Optional

from agent.turn_author import is_owner_turn, owner_words
from gateway.audience.model import Audience
from gateway.audience.posture import audience_of_key
from gateway.desk.owner import owner_contact
from gateway.message_timestamps import strip_leading_message_timestamps
from gateway.session_context import bound_session_key, get_session_env
from tools.bot_dm_wire import DeliveryKey, split_sender_stamp
from bots.roster_probe import NO_REPLY_MARKER
from tools.owner_decisions.matching import (
    MAX_TOPIC_WORDS, asks_permission, content_words, names_action, topic_from,
)
from tools.owner_decisions.model import Decision, DecisionRefused, NewDecision
from tools.owner_decisions.store import DecisionStore

logger = logging.getLogger(__name__)

LOCAL_VIEWER = "local-viewer"
LIVE_APPROVER = "live-approver"
_LOCAL_PLATFORMS = frozenset({"local", "cli", "tui", "desktop", "gui", "ios", "acp"})
_HEADER = re.compile(r"^[\s#*_-]*owner decisions?[\s*_]*:[\s*_]*(?P<rest>.*?)[\s*_]*$", re.IGNORECASE)
_BULLET = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+(?P<item>.+)$")
_NEXT_FIELD = re.compile(r"^[\s#*_-]*(?:owner said\b|owner decisions?\b|(?:constraints|reply needed|part)\s*:)",
                         re.IGNORECASE)
_NO_DECISION = re.compile(r"^[(\[]?\s*(?:none|n/a|nothing|no decisions?)\b", re.IGNORECASE)
_SENTENCE_END = re.compile(r"(?<=[.!?？！。])\s+")
_FENCE = "```"
_QUOTE_LINE = re.compile(r"^\s*(?:>|&gt;)")
_QUOTE_TO_END = re.compile(r"^\s*(?:>>>|&gt;&gt;&gt;)")
_MENTION = re.compile(r"<[@!][^>]*>")
_QUOTE_MARKS = " \"'“”‘’"
_BARE_ASSENT = frozenset({"yes", "y", "no", "n", "ok", "okay", "sure", "go", "ừ", "được", "không"})
NOT_THE_OWNER = "Only your owner's own message of this turn can be saved as a decision."
NOT_THEIR_WORDS = ("`text` must be whole sentences copied word for word from your owner's message of this turn, "
                   "and must say what was decided.")
REMOVED_SINCE = "This message's decision was already saved and has since been removed."


def member_session() -> bool:
    return audience_of_key(bound_session_key()) is Audience.MEMBER


def on_owner_surface() -> bool:
    platform = get_session_env("HERMES_SESSION_PLATFORM")
    return not member_session() and (not platform or is_owner_actor(get_session_env("HERMES_SESSION_ACTOR_ID")))


def is_owner_actor(actor: str) -> bool:
    platform = get_session_env("HERMES_SESSION_PLATFORM")
    if actor in (LOCAL_VIEWER, LIVE_APPROVER) or platform in _LOCAL_PLATFORMS:
        return True
    contact = owner_contact(platform, get_session_env("HERMES_SESSION_SCOPE_ID"))
    return contact is not None and bool(actor) and actor == contact.user_id


def owner_answered(responders: Optional[Collection[str]]) -> bool:
    """``responders`` is who the chat surface let answer one card; ``None`` means the callback was a
    local viewer, which reports nobody and may run with no platform bound (the classic CLI)."""
    if responders is None:
        platform = get_session_env("HERMES_SESSION_PLATFORM")
        return not platform or platform in _LOCAL_PLATFORMS
    return bool(responders) and all(is_owner_actor(actor) for actor in responders)


def answered_by_owner(reply: Mapping, qid: str) -> bool:
    """A surface that names who answered must name the owner; one that names nobody is a local viewer."""
    answered_by = reply.get("answered_by")
    return answered_by is None or owner_answered(answered_by.get(qid, ()))


def answered_by_live_approver(reply: Mapping, qid: str) -> bool:
    """The answer came through the gateway from an attached viewer that may approve; a surface that names nobody
    proves no such viewer."""
    return LIVE_APPROVER in (reply.get("answered_by") or {}).get(qid, ())


def _unquoted_lines(text: str) -> list[str]:
    """``text`` line by line, with quoted and fenced lines blanked: they are somebody else's words."""
    kept: list[str] = []
    fenced = False
    for line in text.splitlines():
        if _QUOTE_TO_END.match(line):
            break
        fences = line.count(_FENCE)
        kept.append("" if fenced or fences or _QUOTE_LINE.match(line) else line)
        fenced ^= fences % 2 == 1
    return kept


def decision_lines(body: str) -> list[str]:
    found: list[str] = []
    lines = _unquoted_lines(body)
    for start, line in enumerate(lines):
        header = _HEADER.match(line)
        if header is None or _NO_DECISION.match(header["rest"]):
            continue
        rest = header["rest"]
        items = [*([rest] if rest else []), *_block_under(lines[start + 1:], after_text=bool(rest))]
        if items and not _NO_DECISION.match(items[0]):
            found.extend(item for item in items if not _NO_DECISION.match(item))
    return found


def _block_under(lines: Sequence[str], *, after_text: bool) -> list[str]:
    """The lines a header owns. After text on the header line only bullets continue it; a list set off
    by a blank line must be bulleted, so a following paragraph is never read as decisions."""
    block: list[str] = []
    bullets_only, set_off = after_text, False
    for line in lines:
        if not line.strip():
            if block or after_text:
                break
            set_off = True
            continue
        if _NEXT_FIELD.match(line):
            break
        bullet = _BULLET.match(line)
        if not block and not after_text:
            bullets_only = bullet is not None
        if bullet is None and (bullets_only or set_off):
            break
        block.append((bullet["item"] if bullet else line).strip())
    return block


def _line_topic(line: str) -> str:
    head, colon, tail = line.partition(":")
    if colon and tail.strip() and 0 < len(head.split()) <= MAX_TOPIC_WORDS:
        return head
    return topic_from(line) or line


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()[:32]


def record_handoff(author: Optional[Mapping], message: str, message_id: Optional[str]) -> list[Decision]:
    sender = str((author or {}).get("id") or "")
    if not (author and author.get("is_bot") and sender.startswith("bot:")) or member_session():
        return []
    text = strip_leading_message_timestamps(message)[0]
    stamp = split_sender_stamp(text)
    if stamp is None:
        return []
    key = DeliveryKey.from_request_id(message_id)
    source = f"handoff:{key.delivery_id if key else _digest(text)}"
    saved = []
    for line in decision_lines(stamp.body.removeprefix(NO_REPLY_MARKER).lstrip()):
        try:
            entry = DecisionStore().store(NewDecision(text=line, topic=_line_topic(line), source=source))
        except DecisionRefused as refused:
            logger.warning("handoff decision not saved (%s): %s", source, refused)
        else:
            saved.extend([entry] if entry else [])
    return saved


def unsavable(asked: Sequence[dict]) -> frozenset[str]:
    """The questions whose answer is never a decision: a send approval, or any asked for a member."""
    member = member_session()
    return frozenset(entry["qid"] for entry in asked if member or entry["send"])


def record_answer(home: Optional[Path], question: str, choices: Sequence[str], value: object, source: str) -> None:
    """Save an answer the caller has established is the owner's; leave to act is never saved."""
    if asks_permission(question, choices):
        return
    answer = ", ".join(value) if isinstance(value, list) else str(value)
    new = NewDecision(text=f"{answer} (asked: {question})",
                      topic=" ".join(content_words(question)) or question, source=source)
    try:
        DecisionStore(home).store(new)
    except (OSError, ValueError, RuntimeError) as exc:
        logger.warning("clarify answer not saved (%s): %s", source, exc)


def record_clarify(asked: Sequence[dict], responses: Sequence[dict], reply: Mapping,
                   call_id: Optional[str] = None) -> None:
    call_id = call_id or uuid.uuid4().hex
    skipped = unsavable(asked)
    answered_by = reply.get("answered_by")
    for entry, response in zip(asked, responses):
        if entry["qid"] in skipped or response["status"] != "answered":
            continue
        if owner_answered(None if answered_by is None else answered_by.get(entry["qid"], ())):
            record_answer(None, entry["question"], entry["choices_offered"] or (), response["user_response"],
                          f"clarify:{call_id}:{entry['qid']}:{uuid.uuid4().hex[:8]}")


def _sentences(text: str) -> list[tuple[str, bool]]:
    """``(words, is_question)`` for each sentence the author wrote themselves. A line break alone does
    not end a sentence, so no part of a wrapped sentence can be quoted as the whole."""
    units: list[str] = []
    current: list[str] = []
    for line in [*_unquoted_lines(text), ""]:
        bullet = _BULLET.match(line)
        if current and (bullet or not line.strip()):
            units.append(" ".join(current))
            current = []
        if line.strip():
            current.append(bullet["item"] if bullet else line)
    found = []
    for unit in units:
        folded = unicodedata.normalize("NFC", _MENTION.sub(" ", unit)).casefold()
        for raw in _SENTENCE_END.split(folded):
            sentence = " ".join(raw.split()).strip(_QUOTE_MARKS)
            words = sentence.rstrip(f".!;？！。?{_QUOTE_MARKS}")
            if words:
                ending = sentence[len(words):]
                found.append((words, "?" in ending or "？" in ending))
    return found


def _quotes_whole_sentences(message: str, quote: str) -> bool:
    said = _sentences(message)
    quoted = [words for words, _ in _sentences(quote)]
    if not quoted or all(words in _BARE_ASSENT for words in quoted):
        return False
    stated = [(words, False) for words in quoted]
    return any(said[i:i + len(stated)] == stated for i in range(len(said) - len(stated) + 1))


def record_stated(topic: str, text: str) -> Decision:
    if not on_owner_surface() or not is_owner_turn():
        raise DecisionRefused(NOT_THE_OWNER)
    words = owner_words()
    if not words or names_action(topic) or not _quotes_whole_sentences(words, text):
        raise DecisionRefused(NOT_THEIR_WORDS)
    platform = get_session_env("HERMES_SESSION_PLATFORM") or "cli"
    message_id = get_session_env("HERMES_SESSION_MESSAGE_ID")
    origin = f"{get_session_env('HERMES_SESSION_CHAT_ID')}:{message_id}" if message_id else uuid.uuid4().hex
    saved = DecisionStore().store(NewDecision(text=text, topic=topic, source=f"message:{platform}:{origin}"))
    if saved is None:
        raise DecisionRefused(REMOVED_SINCE)
    return saved
