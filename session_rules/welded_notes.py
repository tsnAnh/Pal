"""Rows an alternation repair welded a bot's hidden note into, shown as the person's own message."""

from __future__ import annotations

import json
from typing import Any, Mapping, Optional

from session_rules.turns import (
    ABSORBED_MESSAGE_UIDS, PERSON_WORDS, STEER_DISPLAY_KIND, flatten_message_text, message_uid_or_none, person_words,
    uid_list,
)


def _welded_words(content: str, parts: list[Optional[tuple[bool, str]]]) -> Optional[str]:
    """What a person typed in *content*, a row welded from *parts* in text order: ``(typed, text)`` for a
    constituent whose original is stored, None for the one that is gone (typed, see ``_provably_typed``).
    None when *content* is not those constituents joined, so the words cannot be told from the note."""
    rest, typed = content, []
    for position, part in enumerate(parts):
        if part is not None:
            if not rest.startswith(part[1]):
                return None
            rest = rest[len(part[1]):].removeprefix("\n\n")
            if part[0]:
                typed.append(part[1])
            continue
        following = next((later for later in parts[position + 1:] if later is not None), None)
        end = len(rest) if following is None else rest.find(following[1])
        if end < 0:
            return None
        typed.append(rest[:end].removesuffix("\n\n"))
        rest = rest[end:]
    return None if rest else "\n\n".join(words for words in typed if words)


def _provably_typed(parts: list[Optional[tuple[bool, str]]]) -> bool:
    """May a constituent whose original is gone be read as the person's words? Only in the one shape the merge
    proves: the row's own uid is a stored hidden note and a single row was absorbed. The display kind is dropped
    only when a plain row joins a hidden one, so that one absorbed row is the person's; with more rows, or an
    unknown first one, the gone row could as well be a second note or the person's own earlier message."""
    return len(parts) == 2 and parts[0] is not None and not parts[0][0] and parts[1] is None


def _absorbed_uids_of(row: Mapping[str, Any]) -> list[str]:
    value = row.get(ABSORBED_MESSAGE_UIDS, row.get("absorbed_message_uids"))
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return []
    return uid_list(value)


def with_welded_notes_resolved(rows: list[Any]) -> list[Any]:
    """*rows* (a display read, archived originals included) with each user row an earlier build welded a hidden
    note into resolved the way ``_merge_consecutive_users`` stamps one now: the row stands for the person's
    message (their words, time and uid, in the slot of their original) and the note stays its own hidden row.
    A row whose originals are gone or do not add up to it is left as stored."""
    healed = rows
    for row in rows:
        if not (isinstance(row, dict) and row.get("role") == "user" and not row.get("display_kind")
                and person_words(row) is None and isinstance(row.get("content"), str)
                and message_uid_or_none(row) and (absorbed := _absorbed_uids_of(row))):
            continue
        originals = [
            next((other for other in healed if other is not row and isinstance(other, dict)
                  and message_uid_or_none(other) == uid), None) for uid in (message_uid_or_none(row), *absorbed)]
        parts = [None if original is None else (
            not original.get("display_kind") or original.get("display_kind") == STEER_DISPLAY_KIND,
            flatten_message_text(original.get("content"))) for original in originals]
        gone = None in parts
        noted = any(part is not None and not part[0] for part in parts)
        spoken = gone or any(part is not None and part[0] for part in parts)
        if (gone and not _provably_typed(parts)) or not (noted and spoken) or (
                words := _welded_words(row["content"], parts)) is None:
            continue
        typed_originals = [o for o, part in zip(originals, parts) if part is not None and part[0]]
        note = next((o for o, part in zip(originals, parts) if part is not None and not part[0]), None)
        resolved = {**row, "display_metadata": {**(row.get("display_metadata") or {}), PERSON_WORDS: words}}
        if typed_originals:
            resolved["message_uid"] = message_uid_or_none(typed_originals[0])
            if typed_originals[0].get("timestamp") is not None:
                resolved["timestamp"] = typed_originals[0]["timestamp"]
        laid: list[Any] = []
        for other in healed:
            if other is row or any(other is original for original in typed_originals[1:]):
                continue
            laid.append(resolved if typed_originals and other is typed_originals[0] else other)
            if not typed_originals and other is note:
                laid.append(resolved)
        healed = laid
    return healed
