"""``hermes kanban batch``: one process answers many kanban requests.

Each stdin line is one JSON request ``{"args": [...], "stdin": "text" | null}``; each answer is one
JSON line ``{"code": int, "stdout": str, "stderr": str}`` on the real stdout, flushed, until EOF. A
request runs through the same argparse tree and dispatcher as ``hermes kanban <args>``, so board
pinning, validation, identity and exit codes are identical. Dispatch is injected so this module
stays below ``kanban``.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import sys
from dataclasses import dataclass
from typing import Callable, Iterator, Optional, TextIO


@dataclass(frozen=True)
class Request:
    args: tuple[str, ...]
    stdin: str


def parse_request(line: str) -> Request:
    try:
        raw = json.loads(line)
    except ValueError as exc:
        raise ValueError(f"not JSON: {exc}") from None
    if not isinstance(raw, dict):
        raise ValueError("a request is a JSON object")
    args, text = raw.get("args"), raw.get("stdin")
    if not isinstance(args, list) or not all(isinstance(a, str) for a in args):
        raise ValueError('"args" must be a list of strings')
    if text is not None and not isinstance(text, str):
        raise ValueError('"stdin" must be a string or null')
    return Request(tuple(args), text or "")


def _exit_code(exc: SystemExit, stderr: io.StringIO) -> int:
    if exc.code is None:
        return 0
    if isinstance(exc.code, int):
        return exc.code
    print(exc.code, file=stderr)
    return 1


def _answer(request: Request, parser: argparse.ArgumentParser, board: Optional[str],
            dispatch: Callable[[argparse.Namespace], int]) -> dict:
    out, err = io.StringIO(), io.StringIO()
    argv = ["--board", board, *request.args] if board else list(request.args)
    code = 1
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), _stdin_text(request.stdin):
        try:
            args = parser.parse_args(argv)
            if getattr(args, "kanban_action", None) == "batch":
                print("kanban: batch cannot be nested", file=err)
                code = 2
            else:
                code = int(dispatch(args) or 0)
        except SystemExit as exc:
            code = _exit_code(exc, err)
        except Exception as exc:  # health: allow BLE001 -- one failed request must not end the loop; the reply carries the error
            print(f"kanban: batch request failed: {exc}", file=err)
    return {"code": code, "stdout": out.getvalue(), "stderr": err.getvalue()}


@contextlib.contextmanager
def _stdin_text(text: str) -> Iterator[None]:
    previous, sys.stdin = sys.stdin, io.StringIO(text)
    try:
        yield
    finally:
        sys.stdin = previous


@contextlib.contextmanager
def _claimed_stdio() -> Iterator[tuple[TextIO, TextIO]]:
    """Private duplicates of the protocol fds, with 0 and 1 pointed away from them.

    A handler or a child process it spawns that touches fd 0 or fd 1 would otherwise eat a request
    or corrupt a reply.
    """
    saved_in, saved_out = os.dup(0), os.dup(1)
    requests = os.fdopen(os.dup(saved_in), "r", encoding="utf-8-sig", newline="\n")
    replies = os.fdopen(os.dup(saved_out), "w", encoding="ascii", newline="\n")
    null = os.open(os.devnull, os.O_RDONLY)
    try:
        os.dup2(null, 0)
        os.dup2(2, 1)
        yield requests, replies
    finally:
        os.dup2(saved_in, 0)
        os.dup2(saved_out, 1)
        for fd in (null, saved_in, saved_out):
            os.close(fd)
        replies.close()
        requests.close()


def serve_batch(args: argparse.Namespace, dispatch: Callable[[argparse.Namespace], int]) -> int:
    parser = getattr(args, "_kanban_parser", None)
    if parser is None:
        print("kanban: batch needs the kanban parser", file=sys.stderr)
        return 2
    board = getattr(args, "board", None)
    with _claimed_stdio() as (requests, replies):
        for line in requests:
            try:
                reply = _answer(parse_request(line), parser, board, dispatch)
            except ValueError as exc:
                reply = {"code": 2, "stdout": "", "stderr": f"kanban: bad batch request: {exc}\n"}
            replies.write(json.dumps(reply) + "\n")
            replies.flush()
    return 0
