"""The process identity a ledger row is stamped with: a pid plus that process's start time, so a reused pid is not mistaken for the owner."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

__all__ = ["OwnerStamp", "RecordedOwner"]


@dataclass(frozen=True, slots=True)
class OwnerStamp:
    """The calling process as a ledger owner: its pid and its process start time (``None`` when unreadable), minted by the caller."""

    pid: int
    started_at: Optional[int]


@dataclass(frozen=True, slots=True)
class RecordedOwner:
    """An owner stamp as stored on a ledger row, NULLs kept; the verbs match it with ``IS``."""

    pid: Optional[int]
    started_at: Optional[int]
