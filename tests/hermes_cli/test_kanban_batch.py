"""``hermes kanban batch``: one process, one JSON reply per request, identical to the plain CLI.

Failure modes covered: a reply that differs from the plain call (validation, exit code, output); a
bad line, an argparse error, an unknown task or a nested batch ending the loop; a request's board
pin or stdin text surviving into the next request; a handler or its child process writing on the
reply channel or eating a request line.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
TIMEOUT = 120


@pytest.fixture
def home(tmp_path, monkeypatch):
    root = tmp_path / ".hermes"
    root.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(root))
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    return root


def kanban(*args: str, stdin: str = "") -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "hermes_cli.main", "kanban", *args], cwd=REPO,
                          input=stdin, capture_output=True, text=True, timeout=TIMEOUT, check=False)


def batch(requests: list, *flags: str) -> list[dict]:
    lines = [r if isinstance(r, str) else json.dumps(r) for r in requests]
    done = subprocess.run([sys.executable, "-m", "hermes_cli.main", "kanban", *flags, "batch"], cwd=REPO,
                          input="".join(f"{line}\n" for line in lines), capture_output=True, text=True,
                          timeout=TIMEOUT, check=False)
    assert done.returncode == 0, done.stderr
    return [json.loads(line) for line in done.stdout.splitlines()]


def request(*args: str, stdin: str | None = None) -> dict:
    return {"args": list(args), "stdin": stdin}


def created_id(reply: dict) -> str:
    return json.loads(reply["stdout"])["id"]


def normalized(text: str, task_id: str) -> str:
    text = text.replace(task_id, "<id>")
    text = re.sub(r"'lock': '[^']*'|'expires': \d+|\b\d{10}\b|\d{4}-\d\d-\d\d \d\d:\d\d|(?<=\[run )\d+|(?<='run_id': )\d+|(?<=#)\d+",
                  "<volatile>", text)
    return text


def tasks(*flags: str) -> dict[str, dict]:
    return {t["title"]: t for t in json.loads(kanban(*flags, "list", "--json").stdout)}


def test_batch_replies_match_the_plain_cli(home):
    plain_id = created_id({"stdout": kanban("create", "plain card", "--json").stdout})
    plain = [kanban(*args) for args in (
        ("edit", plain_id, "--title", "renamed"), ("claim", plain_id), ("show", plain_id),
        ("edit", "t_missing", "--title", "x"), ("show", "t_missing"), ("show",))]

    first = batch([request("create", "batch card", "--json")])
    batch_id = created_id(first[0])
    replies = batch([request(*args) for args in (
        ("edit", batch_id, "--title", "renamed"), ("claim", batch_id), ("show", batch_id),
        ("edit", "t_missing", "--title", "x"), ("show", "t_missing"), ("show",))])

    assert len(replies) == len(plain)
    for reply, direct in zip(replies, plain, strict=True):
        assert reply["code"] == direct.returncode
        assert normalized(reply["stdout"], batch_id) == normalized(direct.stdout, plain_id)
        assert normalized(reply["stderr"], batch_id) == normalized(direct.stderr, plain_id)


def test_failed_requests_answer_nonzero_and_the_loop_continues(home):
    replies = batch([
        "not json", "[]", {"args": "list"}, {"args": ["list", 1]}, {"args": [], "stdin": 3},
        request("show", "t_missing"), request("--bogus"), request("batch"),
        request("create", "survivor", "--json"), request("list", "--json"),
    ])
    assert [r["code"] != 0 for r in replies] == [True] * 8 + [False, False]
    assert all(r["stderr"].strip() for r in replies[:8])
    assert "cannot be nested" in replies[7]["stderr"]
    assert [t["title"] for t in json.loads(replies[9]["stdout"])] == ["survivor"]


def test_one_request_leaves_no_board_pin_or_stdin_for_the_next(home):
    assert kanban("boards", "create", "other").returncode == 0
    replies = batch([
        request("--board", "other", "create", "on other", "--json"),
        request("create", "on default", "--body-file", "-", "--json", stdin="piped body"),
        request("create", "no body", "--body-file", "-", "--json"),
        request("--board", "missing", "list"),
        request("create", "still default", "--json"),
    ])
    assert [r["code"] for r in replies] == [0, 0, 0, 1, 0]
    assert "does not exist" in replies[3]["stderr"]
    assert set(tasks()) == {"on default", "no body", "still default"}
    assert set(tasks("--board", "other")) == {"on other"}
    assert tasks()["on default"]["body"].strip() == "piped body"
    assert not tasks()["no body"]["body"]


def test_board_flag_pins_every_request_unless_the_request_overrides_it(home):
    assert kanban("boards", "create", "other").returncode == 0
    batch([request("create", "pinned", "--json"), request("--board", "default", "create", "overridden", "--json")],
          "--board", "other")
    assert set(tasks("--board", "other")) == {"pinned"}
    assert set(tasks()) == {"overridden"}


def test_reply_channel_carries_only_replies(tmp_path):
    script = textwrap.dedent("""
        import argparse, os, subprocess, sys
        from hermes_cli.kanban_batch import serve_batch

        def dispatch(args):
            os.write(1, b"leak from handler\\n")
            subprocess.run(["echo", "leak from child"], check=False)
            subprocess.run([sys.executable, "-c", "import sys; sys.stdin.read()"], check=False)
            print("captured", sys.stdin.read())
            return 0

        parser = argparse.ArgumentParser()
        parser.add_argument("--board")
        ns = parser.parse_args([])
        ns._kanban_parser = parser
        raise SystemExit(serve_batch(ns, dispatch))
    """)
    lines = [json.dumps({"args": [], "stdin": f"text {n}"}) for n in range(3)]
    done = subprocess.run([sys.executable, "-c", script], cwd=REPO, input="\n".join(lines) + "\n",
                          capture_output=True, text=True, timeout=TIMEOUT, check=False)
    assert done.returncode == 0, done.stderr
    replies = [json.loads(line) for line in done.stdout.splitlines()]
    assert [r["stdout"] for r in replies] == [f"captured text {n}\n" for n in range(3)]
    assert "leak from handler" in done.stderr and "leak from child" in done.stderr
