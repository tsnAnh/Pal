"""Stdio JSON-RPC transport to one ACP agent process: spawn, frame, dispatch, tear down.

The process starts in its own session (process group on Windows) so ``terminate`` reaches every
descendant; its environment is exactly what the caller passes, never ``os.environ``.
"""

from __future__ import annotations

import contextlib
import io
import itertools
import json
import logging
import os
import queue
import signal
import subprocess
import sys
import threading
import time
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import TracebackType
from typing import Any

from agent.acp_client import _jsonrpc_error, _jsonrpc_result, _send_line
from hermes_cli._subprocess_compat import windows_hide_flags
from hermes_cli.process_identity import release_process_group_once_empty, spawn_owned
from hermes_scope import carry

logger = logging.getLogger(__name__)

MAX_LINE_BYTES = 1 << 20
STDERR_TAIL_LINES = 40
TERMINATE_GRACE_SECONDS = 2.0
_POLL_SECONDS = 0.1
_EXIT_DRAIN_SECONDS = 0.5
_JOIN_SECONDS = 2.0
_EOF = object()
_METHOD_NOT_FOUND = -32601
_INTERNAL_ERROR = -32603


class AgentRpcError(Exception):
    def __init__(self, code: int, message: str, data: Any = None) -> None:
        super().__init__(f"agent error {code}: {message}")
        self.code = code
        self.message = message
        self.data = data


class AgentExited(Exception):
    def __init__(self, stderr_tail: str = "", returncode: int | None = None) -> None:
        super().__init__(f"agent process ended (exit code {returncode})")
        self.stderr_tail = stderr_tail
        self.returncode = returncode


class RpcMethodError(Exception):
    """Raised by a server-request handler to answer the agent with a specific JSON-RPC error."""

    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


ServerRequestHandler = Callable[[str, Any], Any]
NotificationHandler = Callable[[str, Any], None]


@dataclass
class _Pending:
    event: threading.Event = field(default_factory=threading.Event)
    result: Any = None
    error: Exception | None = None


class AgentProcess:
    def __init__(
        self,
        argv: Sequence[str],
        *,
        cwd: Path,
        env: Mapping[str, str],
        server_request_handler: ServerRequestHandler | None = None,
        on_notification: NotificationHandler | None = None,
    ) -> None:
        self._handler = server_request_handler
        self._on_notification = on_notification
        self._pending: dict[int, _Pending] = {}
        self._ids = itertools.count(1)
        self._state_lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._terminate_lock = threading.Lock()
        self._exit: AgentExited | None = None
        self._terminated = False
        self._inbox: queue.Queue[Any] = queue.Queue()
        self._stderr_tail: deque[str] = deque(maxlen=STDERR_TAIL_LINES)
        self.dropped_lines = 0
        self._proc = spawn_owned(
            list(argv),
            purpose="acp-requester-agent",
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=cwd,
            env=dict(env),
            creationflags=windows_hide_flags(),
        )
        assert self._proc.stdin and self._proc.stdout and self._proc.stderr
        self._stdin = io.TextIOWrapper(self._proc.stdin, encoding="utf-8", newline="\n")
        self._threads = [
            threading.Thread(target=carry(self._read_stdout), daemon=True),
            threading.Thread(target=carry(self._read_stderr), daemon=True),
            threading.Thread(target=carry(self._dispatch), daemon=True),
        ]
        for thread in self._threads:
            thread.start()

    @property
    def pid(self) -> int:
        return self._proc.pid

    @property
    def alive(self) -> bool:
        return self._exit is None and self._proc.poll() is None

    @property
    def stderr_tail(self) -> str:
        return "\n".join(self._stderr_tail)

    def request(self, method: str, params: Any, timeout: float | None = None) -> Any:
        pending = _Pending()
        with self._state_lock:
            if self._exit is not None:
                raise self._exit
            request_id = next(self._ids)
            self._pending[request_id] = pending
        try:
            self._send(
                {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}
            )
            if not pending.event.wait(timeout):
                raise TimeoutError(f"no response to {method} within {timeout}s")
        finally:
            with self._state_lock:
                self._pending.pop(request_id, None)
        if pending.error is not None:
            raise pending.error
        return pending.result

    def notify(self, method: str, params: Any) -> None:
        self._send({"jsonrpc": "2.0", "method": method, "params": params})

    def terminate(self) -> None:
        with self._terminate_lock:
            if self._terminated:
                return
            self._terminated = True
            self._fail_pending(AgentExited(self.stderr_tail, self._proc.poll()))
            _kill_group(self._proc)
            current = threading.current_thread()
            for thread in self._threads:
                if thread is not current:
                    thread.join(_JOIN_SECONDS)
            for stream in (self._stdin, self._proc.stdout, self._proc.stderr):
                with contextlib.suppress(OSError, ValueError):
                    stream.close()

    def __enter__(self) -> AgentProcess:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.terminate()

    def _send(self, message: dict[str, Any]) -> None:
        with self._write_lock:
            try:
                _send_line(self._proc, self._stdin, message)
            except ValueError:
                if self._exit is None:
                    raise

    def _fail_pending(self, exc: AgentExited) -> None:
        with self._state_lock:
            if self._exit is None:
                self._exit = exc
            waiting = list(self._pending.values())
        for pending in waiting:
            pending.error = self._exit
            pending.event.set()

    def _read_stdout(self) -> None:
        stream = self._proc.stdout
        assert stream is not None
        dropping = False
        for chunk in iter(lambda: stream.readline(MAX_LINE_BYTES + 1), b""):
            complete = chunk.endswith(b"\n")
            if dropping:
                dropping = not complete
                continue
            if not complete and len(chunk) > MAX_LINE_BYTES:
                self.dropped_lines += 1
                dropping = True
                continue
            try:
                message = json.loads(chunk)
            except ValueError:
                message = None
            if isinstance(message, dict):
                self._inbox.put(message)
            else:
                self.dropped_lines += 1
        self._inbox.put(_EOF)

    def _read_stderr(self) -> None:
        stream = self._proc.stderr
        assert stream is not None
        for line in iter(stream.readline, b""):
            self._stderr_tail.append(line.decode("utf-8", "replace").rstrip("\n"))

    def _dispatch(self) -> None:
        exit_seen: float | None = None
        while True:
            try:
                message = self._inbox.get(timeout=_POLL_SECONDS)
            except queue.Empty:
                if self._proc.poll() is None:
                    continue
                exit_seen = exit_seen or time.monotonic()
                if time.monotonic() - exit_seen < _EXIT_DRAIN_SECONDS:
                    continue
                break
            if message is _EOF:
                break
            self._handle(message)
        self._threads[1].join(_JOIN_SECONDS)
        with contextlib.suppress(subprocess.TimeoutExpired):
            self._proc.wait(timeout=_JOIN_SECONDS)
        self._fail_pending(AgentExited(self.stderr_tail, self._proc.poll()))

    def _handle(self, message: dict[str, Any]) -> None:
        method = message.get("method")
        if isinstance(method, str):
            if "id" in message:
                self._serve(message["id"], method, message.get("params"))
            elif self._on_notification is not None:
                try:
                    self._on_notification(method, message.get("params"))
                except Exception:
                    logger.warning(
                        "agent notification handler failed for %s",
                        method,
                        exc_info=True,
                    )
            return
        message_id = message.get("id")
        with self._state_lock:
            pending = (
                self._pending.get(message_id) if isinstance(message_id, int) else None
            )
        if pending is None:
            return
        if "error" in message:
            pending.error = _rpc_error(message["error"])
        else:
            pending.result = message.get("result")
        pending.event.set()

    def _serve(self, request_id: Any, method: str, params: Any) -> None:
        if self._handler is None:
            reply = _jsonrpc_error(request_id, _METHOD_NOT_FOUND, "method not found")
        else:
            try:
                reply = _jsonrpc_result(request_id, self._handler(method, params))
            except RpcMethodError as exc:
                reply = _jsonrpc_error(request_id, exc.code, exc.message)
            except Exception:
                logger.warning("client handler failed for %s", method, exc_info=True)
                reply = _jsonrpc_error(request_id, _INTERNAL_ERROR, "internal error")
        with contextlib.suppress(OSError):
            self._send(reply)


def _rpc_error(raw: Any) -> AgentRpcError:
    if (
        isinstance(raw, dict)
        and isinstance(raw.get("code"), int)
        and isinstance(raw.get("message"), str)
    ):
        return AgentRpcError(raw["code"], raw["message"], raw.get("data"))
    return AgentRpcError(_INTERNAL_ERROR, "malformed error response")


def _kill_group(proc: subprocess.Popen[bytes]) -> None:
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            creationflags=windows_hide_flags(),
            timeout=TERMINATE_GRACE_SECONDS,
            check=False,
        )
    else:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGTERM)
        with contextlib.suppress(subprocess.TimeoutExpired):
            proc.wait(timeout=TERMINATE_GRACE_SECONDS)
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGKILL)
    with contextlib.suppress(subprocess.TimeoutExpired):
        proc.wait(timeout=_JOIN_SECONDS)
    release_process_group_once_empty(proc.pid, proc=proc)
