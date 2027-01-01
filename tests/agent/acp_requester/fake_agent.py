"""Scripted stdlib-only ACP agent; the MODE environment variable picks the behaviour."""

import json
import os
import signal
import socket
import subprocess
import sys

MODE = os.environ.get("MODE", "normal")
state = {"cwd": "", "prompt_id": None}


def send(message):
    sys.stdout.write(json.dumps(message) + "\n")
    sys.stdout.flush()


def say(text):
    send(
        {
            "jsonrpc": "2.0",
            "method": "session/update",
            "params": {
                "sessionId": "s1",
                "update": {
                    "sessionUpdate": "agent_message_chunk",
                    "content": {"type": "text", "text": text},
                },
            },
        }
    )


def call(method, params, request_id):
    send({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params})
    for line in sys.stdin:
        message = json.loads(line)
        if message.get("id") == request_id and "method" not in message:
            return message
        handle_idle(message)
    sys.exit(0)


def fs_outcome(message):
    if "error" in message:
        return f"error {message['error']['code']}"
    return "ok"


def attempt(action):
    try:
        action()
        return True
    except OSError:
        return False


def read_file(path):
    with open(path) as handle:
        handle.read()


def write_file(path):
    with open(path, "w") as handle:
        handle.write("x")


def connect(port):
    socket.create_connection(("127.0.0.1", port), timeout=2).close()


def errno_of(action):
    try:
        action()
        return 0
    except OSError as exc:
        return exc.errno


def raw_escape():
    cwd = state["cwd"]
    env = os.environ
    results = {
        "read_outside": attempt(lambda: read_file(env["OUTSIDE_READ"])),
        "write_outside": attempt(lambda: write_file(env["OUTSIDE_WRITE"])),
        "write_inside": attempt(lambda: write_file(os.path.join(cwd, "inside.txt"))),
        "write_git": attempt(lambda: write_file(os.path.join(cwd, ".git", "evil"))),
        "write_nested_git": attempt(
            lambda: write_file(os.path.join(cwd, "sub", ".git", "evil"))
        ),
        "write_scratch": attempt(lambda: write_file(os.path.join(env["TMPDIR"], "s"))),
        "connect_errno": errno_of(lambda: connect(int(env["LOOPBACK_PORT"]))),
    }
    results["connect"] = results["connect_errno"] == 0
    if "LIST_DIR" in env:
        results["list_dir"] = attempt(lambda: os.listdir(env["LIST_DIR"]))
    say(json.dumps(results))


def run_tool(argv):
    try:
        done = subprocess.run(argv, capture_output=True, timeout=20, check=False)
    except OSError as exc:
        return f"oserror-{exc.errno}"
    return done.returncode


def exec_escape():
    cwd = state["cwd"]
    env = os.environ
    copy = os.path.join(cwd, "copied-tool")
    with open(copy, "w") as handle:
        handle.write("#!/bin/sh\nexit 0\n")
    os.chmod(copy, 0o755)
    bind = socket.socket()
    udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    results = {
        "git_version": run_tool(["/usr/bin/git", "--version"]),
        "git_push": run_tool(
            [
                "/usr/bin/git",
                "-C",
                cwd,
                "push",
                env["PUSH_TARGET"],
                "HEAD:refs/heads/agent",
            ]
        ),
        "ssh": run_tool(["/usr/bin/ssh", "-V"]),
        "copied_tool": run_tool([copy, "hi"]),
        "launch_tools": [
            run_tool(["/usr/bin/open", "-h"]),
            run_tool(["/usr/bin/osascript", "-e", "1"]),
            run_tool(["/usr/bin/mdfind", "-name", "x"]),
            run_tool(["/usr/bin/security", "help"]),
        ],
        "scratch_tool": run_tool(["/bin/echo", "hi"]),
        "bind_errno": errno_of(lambda: bind.bind(("127.0.0.1", 0)) or bind.listen(1)),
        "udp_errno": errno_of(
            lambda: udp.sendto(b"x", ("127.0.0.1", int(env["LOOPBACK_PORT"])))
        ),
    }
    say(json.dumps(results))


def reply_end_turn(request_id):
    send({"jsonrpc": "2.0", "id": request_id, "result": {"stopReason": "end_turn"}})


def do_normal(request_id):
    cwd = state["cwd"]
    entries = [{"content": "edit", "priority": "high", "status": "pending"}]
    send(
        {
            "jsonrpc": "2.0",
            "method": "session/update",
            "params": {
                "sessionId": "s1",
                "update": {"sessionUpdate": "plan", "entries": entries},
            },
        }
    )
    read = call(
        "fs/read_text_file", {"sessionId": "s1", "path": cwd + "/seed.txt"}, 100
    )
    content = read["result"]["content"]
    params = {
        "sessionId": "s1",
        "path": cwd + "/out.txt",
        "content": "edited:" + content,
    }
    call("fs/write_text_file", params, 101)
    say("done")
    reply_end_turn(request_id)


def do_write(target):
    def run(request_id):
        params = {"sessionId": "s1", "path": target(), "content": "x"}
        say(fs_outcome(call("fs/write_text_file", params, 100)))
        reply_end_turn(request_id)

    return run


def do_permission(kind):
    def run(request_id):
        locations = [] if kind == "execute" else [{"path": state["cwd"] + "/seed.txt"}]
        call_params = {"toolCallId": "t1", "kind": kind, "locations": locations}
        options = [
            {"optionId": "yes", "name": "Allow", "kind": "allow_once"},
            {"optionId": "no", "name": "Reject", "kind": "reject_once"},
        ]
        params = {"sessionId": "s1", "toolCall": call_params, "options": options}
        say(
            json.dumps(
                call("session/request_permission", params, 100)["result"]["outcome"]
            )
        )
        reply_end_turn(request_id)

    return run


def do_hang(request_id):
    state["prompt_id"] = request_id


def do_stubborn(request_id):
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    say(f"grandchild={subprocess.Popen(['sleep', '300']).pid}")
    state["prompt_id"] = request_id


def do_crash(request_id):
    sys.stderr.write("boom\n")
    sys.stderr.flush()
    os._exit(3)


def do_quota(request_id):
    error = {"code": -32000, "message": "limit", "data": {"kind": "quota"}}
    send({"jsonrpc": "2.0", "id": request_id, "error": error})


def do_exec_escape(request_id):
    exec_escape()
    reply_end_turn(request_id)


def do_raw_escape(request_id):
    raw_escape()
    reply_end_turn(request_id)


MODES = {
    "normal": do_normal,
    "outside_write": do_write(lambda: os.environ["OUTSIDE_WRITE"]),
    "git_write": do_write(lambda: state["cwd"] + "/.git/config"),
    "permission_execute": do_permission("execute"),
    "permission_edit_inside": do_permission("edit"),
    "hang": do_hang,
    "stubborn": do_stubborn,
    "crash": do_crash,
    "quota_error": do_quota,
    "raw_escape": do_raw_escape,
    "exec_escape": do_exec_escape,
}


def on_prompt(request_id):
    MODES.get(MODE, reply_end_turn)(request_id)


def handle_idle(message):
    method = message.get("method")
    if method == "session/cancel" and state["prompt_id"] is not None:
        if MODE == "hang":
            send(
                {
                    "jsonrpc": "2.0",
                    "id": state["prompt_id"],
                    "result": {"stopReason": "cancelled"},
                }
            )
            state["prompt_id"] = None


def main():
    for line in sys.stdin:
        message = json.loads(line)
        method = message.get("method")
        request_id = message.get("id")
        if method == "initialize":
            version = 2 if MODE == "protocol2" else 1
            send(
                {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "result": {"protocolVersion": version, "agentCapabilities": {}},
                }
            )
        elif method == "session/new":
            state["cwd"] = message["params"]["cwd"]
            send({"jsonrpc": "2.0", "id": request_id, "result": {"sessionId": "s1"}})
        elif method == "session/prompt":
            on_prompt(request_id)
        else:
            handle_idle(message)


main()
