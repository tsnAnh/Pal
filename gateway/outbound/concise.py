"""Delivery budget for conversational text from managed Slack bots."""

from __future__ import annotations

import re
from pathlib import Path

from gateway.outbound.reply_filter import clean_outbound_text
from tools.bot_mode_drafts import profile_is_bot_managed
from tools.clarify_split import QUESTION_MAX_CHARS

REPLY_MAX_CHARS = 240
_SENTENCE_BREAK = re.compile(r"(?<=[.!?…。！？])\s+")
_LIST_PREFIX = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+")
_FENCE = re.compile(r"```[^\n]*\n.*?(?:```|\Z)", re.DOTALL)


def managed_slack(platform: object, profile_home: Path | None = None) -> bool:
    return getattr(platform, "value", platform) == "slack" and profile_is_bot_managed(profile_home)


def _sentences(text: str) -> list[str]:
    return [
        part.strip()
        for line in text.splitlines()
        for part in _SENTENCE_BREAK.split(_LIST_PREFIX.sub("", line).strip())
        if part.strip()
    ]


def _clip(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    ending = "…?" if text.endswith("?") else "…"
    stem = text[:limit - len(ending)]
    return (stem.rsplit(maxsplit=1)[0] if " " in stem else stem).rstrip() + ending


def concise_question(text: str) -> str:
    """Prefer the first actual question, not a generic replacement or the surrounding recap."""
    text = clean_outbound_text(text, "slack") or ""
    parts = _sentences(text)
    question = next((part for part in parts if part.endswith(("?", "？"))), None)
    return _clip(question or (parts[-1] if parts else text.strip()), QUESTION_MAX_CHARS)


def concise_reply(text: str) -> str:
    """Keep conversational text short after the adapter has already extracted attachments."""
    # Filter before joining paragraphs: some internal markers are only recognized at line start.
    text = clean_outbound_text(text, "slack") or ""
    parts = _sentences(_FENCE.sub("", text))
    if not parts:
        return text  # A standalone code block is a deliverable, not conversational prose.
    if parts[-1].endswith(("?", "？")) and len(parts) > 2:
        return concise_question(text)
    first = _clip(parts[0], REPLY_MAX_CHARS)
    if len(parts) > 1 and len(first) + 1 + len(parts[1]) <= REPLY_MAX_CHARS:
        first += " " + parts[1]
    return "\n\n".join([first, *(_FENCE.findall(text))])
