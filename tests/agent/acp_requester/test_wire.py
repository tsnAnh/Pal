"""Failure cases first: agent crash mid-request; terminate while a request is blocked; agent
ignores SIGTERM; grandchild keeps running; oversized and garbled output lines; handler that
raises; no reply at all; request after exit; parent environment leaking into the child."""

import os
import sys
import textwrap
import time

import pytest

from agent.acp_requester.wire import (
    MAX_LINE_BYTES,
    AgentExited,
    AgentProcess,
    AgentRpcError,
    RpcMethodError,
)

from tests.waiting import wait_until

from .session_support import Background, pid_alive, wait_gone

PRELUDE = """
import json, os, signal, subprocess, sys
def send(m):
    sys.stdout.write(json.dumps(m) + "\\n"); sys.stdout.flush()
def read():
    return json.loads(sys.stdin.readline())
"""


def spawn(tmp_path, body, **kwargs):
    script = tmp_path / "agent.py"
    script.write_text(PRELUDE + textwrap.dedent(body))
    kwargs.setdefault("env", {})
    return AgentProcess([sys.executable, "-I", str(script)], cwd=tmp_path, **kwargs)


def test_normal_exit_is_reaped(tmp_path):
    proc = spawn(
        tmp_path,
        'req = read(); send({"jsonrpc":"2.0","id":req["id"],"result":{"ok":1}})',
    )
    assert proc.request("ping", {}, 5) == {"ok": 1}
    proc.terminate()
    assert not pid_alive(proc.pid)
    proc.terminate()


def test_request_error_is_typed(tmp_path):
    proc = spawn(
        tmp_path,
        'req = read(); send({"jsonrpc":"2.0","id":req["id"],"error":{"code":-32000,"message":"m","data":{"k":1}}})',
    )
    with proc, pytest.raises(AgentRpcError) as caught:
        proc.request("x", {}, 5)
    assert (caught.value.code, caught.value.data) == (-32000, {"k": 1})


def test_crash_surfaces_stderr_tail(tmp_path):
    proc = spawn(
        tmp_path,
        'read(); sys.stderr.write("kaboom\\n"); sys.stderr.flush(); os._exit(3)',
    )
    with proc, pytest.raises(AgentExited) as caught:
        proc.request("x", {}, 5)
    assert "kaboom" in caught.value.stderr_tail
    assert caught.value.returncode == 3
    with pytest.raises(AgentExited):
        proc.request("again", {}, 1)


def test_reply_written_just_before_exit_is_not_lost(tmp_path):
    proc = spawn(
        tmp_path, 'req = read(); send({"jsonrpc":"2.0","id":req["id"],"result":"last"})'
    )
    with proc:
        assert proc.request("x", {}, 5) == "last"


def test_no_reply_times_out(tmp_path):
    proc = spawn(tmp_path, "read(); time = __import__('time'); time.sleep(60)")
    with proc, pytest.raises(TimeoutError):
        proc.request("x", {}, 0.3)


def test_terminate_kills_group_and_unblocks_request(tmp_path):
    pid_file = tmp_path / "grandchild.pid"
    proc = spawn(
        tmp_path,
        f"""
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        child = subprocess.Popen(["sleep", "300"])
        open({str(pid_file)!r}, "w").write(str(child.pid))
        read()
        __import__("time").sleep(300)
        """,
    )
    blocked = Background(lambda: proc.request("x", {}, 60))
    wait_until(pid_file.exists, what="grandchild pid file")
    grandchild = int(pid_file.read_text())
    assert pid_alive(grandchild)
    started = time.monotonic()
    proc.terminate()
    blocked.join()
    assert isinstance(blocked.error, AgentExited)
    assert time.monotonic() - started < 6
    assert wait_gone(grandchild)
    assert not pid_alive(proc.pid)


def test_oversized_and_garbled_lines_are_dropped(tmp_path):
    proc = spawn(
        tmp_path,
        f"""
        req = read()
        sys.stdout.write("not json at all\\n")
        sys.stdout.write("[1, 2]\\n")
        sys.stdout.write("x" * {MAX_LINE_BYTES * 2 + 7} + "\\n")
        send({{"jsonrpc":"2.0","id":req["id"],"result":"survived"}})
        """,
    )
    with proc:
        assert proc.request("x", {}, 10) == "survived"
        assert proc.dropped_lines == 3


def test_server_requests_and_notifications(tmp_path):
    seen = []

    def handler(method, params):
        if method == "boom":
            raise RuntimeError("secret internal detail")
        if method == "refuse":
            raise RpcMethodError(-32601, "nope")
        return {"echo": params}

    proc = spawn(
        tmp_path,
        """
        req = read()
        send({"jsonrpc":"2.0","method":"note","params":{"n":1}})
        replies = []
        for i, method in enumerate(["fine", "refuse", "boom"]):
            send({"jsonrpc":"2.0","id":900+i,"method":method,"params":{"i":i}})
            replies.append(read())
        send({"jsonrpc":"2.0","id":req["id"],"result":replies})
        """,
        server_request_handler=handler,
        on_notification=lambda method, params: seen.append((method, params)),
    )
    with proc:
        replies = proc.request("x", {}, 10)
    assert replies[0]["result"] == {"echo": {"i": 0}}
    assert replies[1]["error"] == {"code": -32601, "message": "nope"}
    assert replies[2]["error"]["code"] == -32603
    assert "secret" not in str(replies[2])
    assert seen == [("note", {"n": 1})]


def test_no_handler_answers_method_not_found(tmp_path):
    proc = spawn(
        tmp_path,
        """
        req = read()
        send({"jsonrpc":"2.0","id":7,"method":"anything","params":{}})
        send({"jsonrpc":"2.0","id":req["id"],"result":read()})
        """,
    )
    with proc:
        assert proc.request("x", {}, 10)["error"]["code"] == -32601


def test_child_gets_only_the_given_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("PARENT_CANARY", "1")
    proc = spawn(
        tmp_path,
        'req = read(); send({"jsonrpc":"2.0","id":req["id"],"result":sorted(os.environ)})',
        env={"ONLY_THIS": "1"},
    )
    with proc:
        keys = proc.request("x", {}, 5)
    assert "ONLY_THIS" in keys and "PARENT_CANARY" not in keys
    assert not os.environ.get("ONLY_THIS")
