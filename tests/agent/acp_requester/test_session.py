"""Failure cases first: agent speaking another protocol version; unknown or missing agent with a
tempting fallback; fs calls escaping by absolute path, symlink, relative path, .git or FIFO;
permission requests for execute, delete, outside paths or with no usable option; cancel before,
during and after a prompt; an agent that ignores cancel and leaves a grandchild; a crash
mid-prompt; a quota error that must stay typed."""

import os
import re
import sys
import time

import pytest

from agent.acp_requester.models import AgentKind, BridgeDenied, DenyReason
from agent.acp_requester.session import (
    AcpAgentSession,
    AdapterRegistry,
    AgentLaunch,
    PermissionPolicy,
    UpdateKind,
    default_launches,
)
from agent.acp_requester.wire import AgentExited, AgentRpcError, RpcMethodError
from agent.acp_requester.workspace_fs import (
    MAX_READ_BYTES,
    MAX_WRITE_BYTES,
    WorkspaceFiles,
)

from tests.waiting import wait_until

from .session_support import (
    Background,
    PassthroughConfinement,
    fake_launch,
    make_workspace,
    pid_alive,
    wait_gone,
)


def open_session(tmp_path, mode, **kwargs):
    workspace = make_workspace(tmp_path)
    env = {k: kwargs.pop(k) for k in ("OUTSIDE_WRITE",) if k in kwargs}
    session = AcpAgentSession(
        fake_launch(mode, **env), workspace, PassthroughConfinement(), **kwargs
    )
    session.start()
    return session, workspace


def messages(updates):
    return "".join(u.text for u in updates if u.kind is UpdateKind.MESSAGE)


def test_normal_session_edits_through_fs_and_records_plan(tmp_path):
    session, workspace = open_session(tmp_path, "normal")
    updates = []
    with session:
        assert session.prompt("go", updates.append) == "end_turn"
    assert (workspace.work / "out.txt").read_text() == "edited:seed\n"
    assert [(e.content, e.status) for e in session.plan] == [("edit", "pending")]
    assert messages(updates) == "done"
    assert any(u.kind is UpdateKind.PLAN for u in updates)


def test_protocol_version_2_is_denied_and_process_stopped(tmp_path):
    workspace = make_workspace(tmp_path)
    session = AcpAgentSession(
        fake_launch("protocol2"), workspace, PassthroughConfinement()
    )
    with pytest.raises(BridgeDenied) as caught:
        session.start()
    assert caught.value.reason is DenyReason.UNSUPPORTED_PROTOCOL
    assert not session._proc.alive


def test_registry_never_falls_back_to_another_agent(tmp_path):
    present = AgentLaunch(AgentKind.CODEX, (sys.executable,))
    missing = AgentLaunch(AgentKind.CLAUDE, ("definitely-not-installed-acp",))
    registry = AdapterRegistry(
        {AgentKind.CODEX: present, AgentKind.CLAUDE: missing},
        search_path=os.path.dirname(sys.executable),
    )
    assert registry.launch_for(AgentKind.CODEX).argv[0] == os.path.join(
        os.path.dirname(sys.executable), os.path.basename(sys.executable)
    )
    for kind in (AgentKind.CLAUDE, AgentKind.OPENCODE):
        with pytest.raises(BridgeDenied) as caught:
            registry.launch_for(kind)
        assert caught.value.reason is DenyReason.UNSUPPORTED_AGENT


def test_default_launches_are_plain_data():
    launches = default_launches()
    assert launches[AgentKind.OPENCODE].argv == ("opencode", "acp")
    assert launches[AgentKind.CODEX].argv == ("codex-acp",)
    assert launches[AgentKind.CLAUDE].argv == ("claude-agent-acp",)
    assert all(
        not launch.env_allow and not launch.read_paths for launch in launches.values()
    )


def test_fs_write_outside_workspace_is_refused_over_the_wire(tmp_path):
    outside = tmp_path / "outside.txt"
    session, _ = open_session(tmp_path, "outside_write", OUTSIDE_WRITE=str(outside))
    updates = []
    with session:
        session.prompt("go", updates.append)
    assert messages(updates) == "error -32602"
    assert not outside.exists()


def test_fs_write_under_git_is_refused_over_the_wire(tmp_path):
    workspace = make_workspace(tmp_path)
    before = (workspace.work / ".git" / "config").read_text()
    session = AcpAgentSession(
        fake_launch("git_write"), workspace, PassthroughConfinement()
    )
    session.start()
    updates = []
    with session:
        session.prompt("go", updates.append)
    assert messages(updates) == "error -32602"
    assert (workspace.work / ".git" / "config").read_text() == before


def test_fs_handlers_confine_every_escape(tmp_path):
    workspace = make_workspace(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("secret")
    (workspace.work / "link").symlink_to(outside)
    (workspace.work / "filelink").symlink_to(outside / "secret.txt")
    (workspace.work / ".git-link").symlink_to(workspace.work / ".git")
    os.mkfifo(workspace.work / "fifo")
    files = WorkspaceFiles(workspace.work)
    work = str(workspace.work)

    def refused(call, params):
        with pytest.raises(RpcMethodError) as caught:
            call(params)
        return caught.value.code

    assert (
        refused(files.read_text_file, {"path": str(outside / "secret.txt")}) == -32602
    )
    assert refused(files.read_text_file, {"path": work + "/filelink"}) == -32602
    assert refused(files.read_text_file, {"path": work + "/link/secret.txt"}) == -32602
    assert (
        refused(files.read_text_file, {"path": work + "/../outside/secret.txt"})
        == -32602
    )
    assert refused(files.read_text_file, {"path": "seed.txt"}) == -32602
    assert refused(files.read_text_file, {"path": ""}) == -32602
    assert refused(files.read_text_file, {"path": work + "/fifo"}) == -32602
    assert refused(files.read_text_file, {"path": work + "/missing.txt"}) == -32002
    write = files.write_text_file
    assert refused(write, {"path": work + "/link/new.txt", "content": "x"}) == -32602
    assert refused(write, {"path": work + "/filelink", "content": "x"}) == -32602
    assert (
        refused(write, {"path": work + "/.git/hooks/pre-commit", "content": "x"})
        == -32602
    )
    assert refused(write, {"path": work + "/.GIT/config", "content": "x"}) == -32602
    assert (
        refused(write, {"path": work + "/.git-link/config", "content": "x"}) == -32602
    )
    assert refused(write, {"path": work + "/sub/.git/config", "content": "x"}) == -32602
    assert refused(write, {"path": work + "/fifo", "content": "x"}) == -32602
    assert refused(write, {"path": work + "/a.txt", "content": 5}) == -32602
    assert (
        refused(
            write, {"path": work + "/a.txt", "content": "x" * (MAX_WRITE_BYTES + 1)}
        )
        == -32602
    )
    assert (outside / "secret.txt").read_text() == "secret"
    assert not (outside / "new.txt").exists()


def test_fs_handlers_read_write_inside(tmp_path):
    workspace = make_workspace(tmp_path)
    files = WorkspaceFiles(workspace.work)
    work = str(workspace.work)
    assert (
        files.write_text_file(
            {"path": work + "/deep/er/a.txt", "content": "l1\nl2\nl3\n"}
        )
        is None
    )
    assert files.read_text_file({"path": work + "/deep/er/a.txt"}) == {
        "content": "l1\nl2\nl3\n"
    }
    assert files.read_text_file(
        {"path": work + "/deep/er/a.txt", "line": 2, "limit": 1}
    ) == {"content": "l2\n"}
    (workspace.work / "big.txt").write_bytes(b"x" * (MAX_READ_BYTES + 1))
    with pytest.raises(RpcMethodError):
        files.read_text_file({"path": work + "/big.txt"})
    files.write_text_file({"path": work + "/a.txt", "content": "short"})
    files.write_text_file({"path": work + "/a.txt", "content": "s"})
    assert (workspace.work / "a.txt").read_text() == "s"


def test_unknown_client_methods_and_sessions_are_refused(tmp_path):
    session, _ = open_session(tmp_path, "normal")
    with session:
        for method in ("terminal/create", "terminal/output", "anything/else"):
            with pytest.raises(RpcMethodError) as caught:
                session._serve(method, {"sessionId": "s1"})
            assert caught.value.code == -32601
        with pytest.raises(RpcMethodError) as caught:
            session._serve("fs/read_text_file", {"sessionId": "other", "path": "/x"})
        assert caught.value.code == -32602


@pytest.fixture
def policy(tmp_path):
    workspace = make_workspace(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (workspace.work / "escape").symlink_to(outside)
    return PermissionPolicy(workspace.work), workspace.work


OPTIONS = [
    {"optionId": "y", "name": "yes", "kind": "allow_once"},
    {"optionId": "a", "name": "always", "kind": "allow_always"},
    {"optionId": "n", "name": "no", "kind": "reject_once"},
]


def ask(policy, kind, paths, options=OPTIONS):
    locations = None if paths is None else [{"path": str(p)} for p in paths]
    call = {"toolCallId": "t", "kind": kind}
    if locations is not None:
        call["locations"] = locations
    return policy.decide({"toolCall": call, "options": options})["outcome"]


def test_permission_policy_table(policy):
    decide, work = policy
    selected = lambda option: {"outcome": "selected", "optionId": option}
    assert ask(decide, "read", [work / "seed.txt"]) == selected("y")
    assert ask(decide, "edit", [work / "seed.txt", work / "new" / "f.py"]) == selected(
        "y"
    )
    denied = [
        ("execute", [work / "seed.txt"]),
        ("delete", [work / "seed.txt"]),
        ("move", [work / "seed.txt"]),
        ("fetch", [work / "seed.txt"]),
        ("search", [work / "seed.txt"]),
        ("other", [work / "seed.txt"]),
        ("mystery", [work / "seed.txt"]),
        ("read", None),
        ("read", []),
        ("read", ["relative.txt"]),
        ("read", [work.parent / "elsewhere.txt"]),
        ("edit", [work / "seed.txt", work.parent / "elsewhere.txt"]),
        ("edit", [work / ".git" / "config"]),
        ("read", [work / "sub" / ".GIT" / "x"]),
        ("edit", [work / "escape" / "f.txt"]),
        ("read", [work / ".." / "elsewhere.txt"]),
    ]
    for kind, paths in denied:
        assert ask(decide, kind, paths) == selected("n"), (kind, paths)
    assert decide.denials == len(denied)


def test_permission_policy_without_usable_options(policy):
    decide, work = policy
    cancelled = {"outcome": "cancelled"}
    only_allow = [{"optionId": "y", "name": "yes", "kind": "allow_once"}]
    assert ask(decide, "execute", [work / "seed.txt"], only_allow) == cancelled
    assert ask(decide, "read", [work / "seed.txt"], []) == cancelled
    no_allow_once = [{"optionId": "n", "name": "no", "kind": "reject_once"}]
    assert ask(decide, "read", [work / "seed.txt"], no_allow_once)["optionId"] == "n"
    assert (
        decide.decide({"toolCall": "junk", "options": "junk"})["outcome"] == cancelled
    )
    assert decide.denials == 4


def test_permission_over_the_wire(tmp_path):
    for mode, expected, denials in (
        ("permission_execute", '"optionId": "no"', 1),
        ("permission_edit_inside", '"optionId": "yes"', 0),
    ):
        session, _ = open_session(tmp_path / mode, mode)
        updates = []
        with session:
            session.prompt("go", updates.append)
            assert expected in messages(updates)
            assert session.permission_denials == denials


def test_cancel_is_honoured_before_kill(tmp_path):
    session, _ = open_session(tmp_path, "hang")
    with session:
        running = Background(lambda: session.prompt("go"))
        wait_until(lambda: not session._idle.is_set(), what="prompt in flight")
        started = time.monotonic()
        session.cancel()
        running.join()
        assert running.result == "cancelled"
        assert time.monotonic() - started < 4
        assert session._proc.alive
        session.cancel()
    session.close()
    session.close()


def test_cancel_before_and_after_prompt_is_safe(tmp_path):
    fresh = AcpAgentSession(
        fake_launch("normal"), make_workspace(tmp_path / "a"), PassthroughConfinement()
    )
    fresh.cancel()
    session, _ = open_session(tmp_path / "b", "normal")
    with session:
        assert session.prompt("go") == "end_turn"
        session.cancel()
        session.cancel()
        assert session.prompt("again") == "cancelled"


def test_stubborn_agent_is_force_killed_with_its_group(tmp_path):
    session, _ = open_session(tmp_path, "stubborn", cancel_grace=0.5)
    updates = []
    running = Background(lambda: session.prompt("go", updates.append))
    wait_until(lambda: "grandchild=" in messages(updates), what="grandchild pid")
    grandchild = int(re.search(r"grandchild=(\d+)", messages(updates)).group(1))
    leader = session._proc.pid
    assert pid_alive(grandchild)
    session.cancel()
    running.join()
    assert isinstance(running.error, AgentExited)
    assert wait_gone(grandchild)
    assert not pid_alive(leader)


def test_crash_mid_prompt_is_typed(tmp_path):
    session, _ = open_session(tmp_path, "crash")
    with session, pytest.raises(AgentExited) as caught:
        session.prompt("go", timeout=10)
    assert "boom" in caught.value.stderr_tail and caught.value.returncode == 3


def test_quota_error_stays_typed_for_the_caller(tmp_path):
    session, _ = open_session(tmp_path, "quota_error")
    with session, pytest.raises(AgentRpcError) as caught:
        session.prompt("go", timeout=10)
    assert caught.value.data == {"kind": "quota"}
    assert caught.value.code == -32000
