from __future__ import annotations

from collections.abc import Callable
from typing import TypeVar

T = TypeVar("T")


class StepFailed(Exception):
    def __init__(self, step: str) -> None:
        super().__init__(step)
        self.step = step


def twice(attempt: Callable[[], T], before_retry: Callable[[], None] = lambda: None) -> T:
    """Run *attempt*, and once more after *before_retry* when it fails; the second failure is the caller's."""
    try:
        return attempt()
    except StepFailed:
        before_retry()
        return attempt()
