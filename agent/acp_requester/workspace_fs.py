"""The ``fs/*`` methods the agent may call on the client, confined to one workspace."""

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path
from typing import Any

from agent.acp_client import _ensure_path_within_cwd
from agent.acp_requester.wire import RpcMethodError

if sys.platform == "darwin":
    import fcntl

MAX_READ_BYTES = 5 * 1024 * 1024
MAX_WRITE_BYTES = 5 * 1024 * 1024
_INVALID_PARAMS = -32602
_NOT_FOUND = -32002
_OPEN_FLAGS = os.O_NOFOLLOW | os.O_NONBLOCK


def has_git_component(path: Path) -> bool:
    return any(part.lower() == ".git" for part in path.parts)


class WorkspaceFiles:
    def __init__(self, work: Path) -> None:
        self._work = work.resolve()

    def read_text_file(self, params: dict[str, Any]) -> dict[str, str]:
        path = self._confined(params)
        try:
            descriptor = os.open(path, os.O_RDONLY | _OPEN_FLAGS)
        except FileNotFoundError:
            raise RpcMethodError(_NOT_FOUND, "file not found") from None
        except OSError:
            raise RpcMethodError(_INVALID_PARAMS, "file cannot be read") from None
        with os.fdopen(descriptor, "rb") as handle:
            self._require_regular_inside(handle.fileno())
            data = handle.read(MAX_READ_BYTES + 1)
        if len(data) > MAX_READ_BYTES:
            raise RpcMethodError(_INVALID_PARAMS, "file is too large")
        return {"content": _slice_lines(data.decode("utf-8", "replace"), params)}

    def write_text_file(self, params: dict[str, Any]) -> None:
        content = params.get("content")
        if not isinstance(content, str):
            raise RpcMethodError(_INVALID_PARAMS, "content must be text")
        data = content.encode("utf-8")
        if len(data) > MAX_WRITE_BYTES:
            raise RpcMethodError(_INVALID_PARAMS, "content is too large")
        path = self._confined(params)
        if has_git_component(path.relative_to(self._work)):
            raise RpcMethodError(_INVALID_PARAMS, "repository metadata is read-only")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | _OPEN_FLAGS, 0o644)
        except OSError:
            raise RpcMethodError(_INVALID_PARAMS, "file cannot be written") from None
        with os.fdopen(descriptor, "wb") as handle:
            self._require_regular_inside(handle.fileno())
            handle.truncate(0)
            handle.write(data)

    def _confined(self, params: dict[str, Any]) -> Path:
        raw = params.get("path")
        if not isinstance(raw, str) or not raw:
            raise RpcMethodError(_INVALID_PARAMS, "path is required")
        try:
            return _ensure_path_within_cwd(raw, str(self._work), verb="Access")
        except PermissionError:
            raise RpcMethodError(
                _INVALID_PARAMS, "path is outside the workspace"
            ) from None

    def _require_regular_inside(self, descriptor: int) -> None:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise RpcMethodError(_INVALID_PARAMS, "not a regular file")
        actual = _descriptor_path(descriptor)
        if actual is not None and not actual.is_relative_to(self._work):
            raise RpcMethodError(_INVALID_PARAMS, "path is outside the workspace")


def _descriptor_path(descriptor: int) -> Path | None:
    if sys.platform == "darwin":
        return Path(
            os.fsdecode(
                fcntl.fcntl(descriptor, fcntl.F_GETPATH, b"\0" * 1024).split(b"\0", 1)[
                    0
                ]
            )
        ).resolve()
    proc_link = Path(f"/proc/self/fd/{descriptor}")
    return Path(os.readlink(proc_link)).resolve() if proc_link.exists() else None


def _slice_lines(text: str, params: dict[str, Any]) -> str:
    line, limit = params.get("line"), params.get("limit")
    start = line - 1 if _is_count(line) and line > 1 else 0
    end = start + limit if _is_count(limit) and limit > 0 else None
    if start == 0 and end is None:
        return text
    return "".join(text.splitlines(keepends=True)[start:end])


def _is_count(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)
