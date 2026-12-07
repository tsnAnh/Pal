"""Long unbroken base64-alphabet runs, which tokenizers price near one token per char instead of one per ~4.

Measured on provider usage: an 85K-char JPEG data URL that rode a tool result as text added 79.7K prompt
tokens (0.93 per char). Prose, JSON, hashes and URLs never hold a run this long without whitespace or punctuation,
and a repetitive run ("xxxx...") tokenizes far denser than random base64, so only runs with a wide alphabet count.
"""

from __future__ import annotations

import re

OPAQUE_RUN_MIN_CHARS = 512
OPAQUE_RUN_MIN_DISTINCT = 32
_DISTINCT_SAMPLE_CHARS = 256

_OPAQUE_RUN_RE = re.compile(rf"(?<![A-Za-z0-9+/_-])[A-Za-z0-9+/_-]{{{OPAQUE_RUN_MIN_CHARS},}}={{0,2}}")


def split_opaque_runs(text: str) -> tuple[str, int]:
    """``(text without its opaque runs, characters those runs held)``; each char of a run costs one token."""
    if len(text) < OPAQUE_RUN_MIN_CHARS:
        return text, 0
    opaque_chars = 0

    def drop(match: re.Match[str]) -> str:
        nonlocal opaque_chars
        run = match.group()
        if len(set(run[:_DISTINCT_SAMPLE_CHARS])) < OPAQUE_RUN_MIN_DISTINCT:
            return run
        opaque_chars += len(run)
        return ""

    return _OPAQUE_RUN_RE.sub(drop, text), opaque_chars
