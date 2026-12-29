"""The ``agent_helpers.py`` of a browser_exec workspace, read so the code guard sees it (#157913).

The harness imports the workspace ``agent_helpers.py`` into its helpers namespace before it runs the code, so
the guard has to check both.
"""
from __future__ import annotations

import importlib.util
import os
import stat
from pathlib import Path
from typing import Optional

_HELPERS_MAX_BYTES = 256 * 1024


class UnreadableHelpers(Exception):
    """The helpers the harness would import cannot be read in full."""


def helpers_source(workspace: Optional[str]) -> str:
    """``agent_helpers.py`` of ``workspace`` decoded the way Python imports it, "" when absent."""
    if not workspace:
        return ""
    path = Path(workspace).expanduser() / "agent_helpers.py"
    raw = _read_regular_file(path)
    if raw is None:
        return ""
    try:
        return importlib.util.decode_source(raw)
    except (SyntaxError, UnicodeDecodeError, LookupError) as exc:
        raise UnreadableHelpers(f"{path} cannot be decoded ({exc})") from exc


def _read_regular_file(path: Path) -> Optional[bytes]:
    """The file's bytes (None when absent): read without blocking or following a FIFO, capped, never truncated."""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise UnreadableHelpers(f"{path} cannot be read ({exc.strerror})") from exc
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise UnreadableHelpers(f"{path} is not a regular file")
        raw = b""
        while len(raw) <= _HELPERS_MAX_BYTES and (chunk := os.read(fd, 65536)):
            raw += chunk
    except OSError as exc:
        raise UnreadableHelpers(f"{path} cannot be read ({exc.strerror})") from exc
    finally:
        os.close(fd)
    if len(raw) > _HELPERS_MAX_BYTES:
        raise UnreadableHelpers(f"{path} is larger than {_HELPERS_MAX_BYTES // 1024} KB")
    return raw
