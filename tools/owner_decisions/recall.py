from __future__ import annotations

import hashlib
import logging
from collections.abc import Mapping, Sequence
from typing import Optional

from tools.owner_decisions.capture import member_session, record_handoff
from tools.owner_decisions.matching import MAX_TOPIC_WORDS, PROFILE_SOURCE, settles
from tools.owner_decisions.model import Decision, Scope, Status
from tools.owner_decisions.store import DecisionStore

logger = logging.getLogger(__name__)

LABEL = "Owner decisions already given (do not ask again unless the owner changes his mind):"
MAX_ENTRIES = 8
BLOCK_TOKEN_CAP = 300
ANSWERED = "answered_from_decisions"
ALREADY_DECIDED = ("A question marked answered_from_decisions was not shown: your owner already decided it. Act on its "
                   "`decision`. Only when your owner is changing their mind, ask it with confirm_change=true.")
_STORE_ERRORS = (OSError, ValueError, RuntimeError)


def turn_block(message: str) -> str:
    # Importing it at module top runs provider discovery, which seeds the Hermes home on import.
    from agent.model_metadata import estimate_tokens_rough

    lines = [LABEL]
    for decision in DecisionStore().lookup(message, limit=MAX_ENTRIES):
        line = f"- [{decision.topic}] {decision.text} ({decision.decided_on()})"
        if estimate_tokens_rough("\n".join([*lines, line])) <= BLOCK_TOKEN_CAP:
            lines.append(line)
    return "\n".join(lines) if len(lines) > 1 else ""


def turn_note(message: str, author: Optional[Mapping], message_id: Optional[str]) -> str:
    if member_session():
        return ""
    try:
        record_handoff(author, message, message_id)
    except _STORE_ERRORS:
        logger.warning("handoff decisions not saved", exc_info=True)
    try:
        return turn_block(message)
    except _STORE_ERRORS:
        logger.warning("owner decisions not read", exc_info=True)
        return ""


def profile_decisions() -> list[Decision]:
    """Memory and user-profile entries written as ``topic: answer``, read as decisions the owner already gave."""
    from tools.memory_tool import get_memory_dir, load_on_disk_store

    store = load_on_disk_store()
    found = []
    for target, entries, filename in (("user", store.user_entries, "USER.md"),
                                      ("memory", store.memory_entries, "MEMORY.md")):
        written = (get_memory_dir() / filename).stat().st_mtime if entries else 0.0
        for entry in entries:
            head, colon, tail = entry.partition(":")
            if colon and tail.strip() and 0 < len(head.split()) <= MAX_TOPIC_WORDS:
                digest = hashlib.sha256(entry.encode("utf-8", "replace")).hexdigest()[:12]
                found.append(Decision(id=f"{target}:{digest}", text=entry.strip(), topic=head.strip(),
                                      scope=Scope.BOT, source=f"{PROFILE_SOURCE}{target}", said_at=written,
                                      supersedes=None, status=Status.ACTIVE))
    return found


def answers_for(questions: Sequence[dict]) -> dict[str, dict]:
    if member_session():
        return {}
    try:
        active = [*DecisionStore().list(), *profile_decisions()]
    except _STORE_ERRORS:
        logger.warning("owner decisions not read", exc_info=True)
        return {}
    found = {}
    for entry in questions:
        decision = None if entry["send"] else next(
            (d for d in active if settles(d, entry["question"], entry["choices_offered"] or ())), None)
        if decision is not None:
            found[entry["qid"]] = {
                "question": entry["question"], "choices_offered": entry["choices_offered"], "status": ANSWERED,
                "user_response": None,
                "decision": {"id": decision.id, "text": decision.text, "topic": decision.topic,
                             "decided_on": decision.decided_on(), "source": decision.source},
            }
    return found
