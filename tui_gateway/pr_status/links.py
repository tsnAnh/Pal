from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from bots.live_delivery import bot_chat_target
from persistence.conversation.messages import TranscriptRead, TranscriptView
from persistence.core.identity import SessionId
from persistence_assembly import open_persistence_reader, profile_scope, store_exists

MAX_PULL_REQUESTS = 20
TRANSCRIPT_ROWS = 2000
_PULL_URL = re.compile(
    r"https://github\.com/([A-Za-z0-9][A-Za-z0-9-]{0,38})/([A-Za-z0-9_.-]{1,100})/pull/([1-9]\d{0,8})(?!\w)")


@dataclass(frozen=True, slots=True)
class PullRef:
    owner: str
    repo: str
    number: int

    @property
    def full_repo(self) -> str:
        return f"{self.owner}/{self.repo}"

    @property
    def url(self) -> str:
        return f"https://github.com/{self.full_repo}/pull/{self.number}"


@dataclass(frozen=True, slots=True)
class Mentions:
    revision: tuple | None
    refs: tuple[PullRef, ...]


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(str(part.get("text") or "") for part in content if isinstance(part, dict))
    return ""


def pull_refs(newest_first: Iterable[str]) -> tuple[PullRef, ...]:
    found: dict[tuple[str, int], PullRef] = {}
    for text in newest_first:
        for match in reversed(list(_PULL_URL.finditer(text))):
            owner, repo, number = match[1], match[2], int(match[3])
            if repo.strip("."):
                found.setdefault((f"{owner}/{repo}".lower(), number), PullRef(owner, repo, number))
        if len(found) >= MAX_PULL_REQUESTS:
            break
    return tuple(found.values())[:MAX_PULL_REQUESTS]


def read_mentions(home: Path, session_id: str, known: Mentions | None = None) -> Mentions:
    scope = profile_scope(home=home)
    if not store_exists(scope):
        return Mentions(None, ())
    with open_persistence_reader(scope.profile_dir) as persistence:
        head = bot_chat_target(persistence, session_id)
        target = SessionId(head.tip if head else session_id)
        revision = persistence.messages.conversation_revision(target, include_lineage=True).as_tuple()
        if known is not None and known.revision == revision:
            return known
        rows = persistence.messages.read_transcript(target, TranscriptRead(
            view=TranscriptView.DISPLAY, include_lineage=True, latest=True, limit=TRANSCRIPT_ROWS,
            tool_preview_chars=200))
        return Mentions(revision, pull_refs(_text(row.content) for row in reversed(rows) if row.role == "assistant"))
