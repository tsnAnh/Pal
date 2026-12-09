"""Delivery budget for Slack clarify questions. Final replies are never clipped."""

from __future__ import annotations

import re

from gateway.outbound.reply_filter import clean_outbound_text
from tools.clarify_split import QUESTION_MAX_CHARS

_SENTENCE_BREAK = re.compile(r"(?<=[.!?…。！？])\s+")
_LIST_PREFIX = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+")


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
