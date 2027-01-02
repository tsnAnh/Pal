"""Failure cases first: agent reads a file under the protected home; writes outside the
workspace, into .git (top level or nested); connects to a loopback listener with network off or
HTTPS-only; profile built from a path with quotes or newlines; a non-macOS host or a missing
sandbox-exec silently running the agent unconfined. Each escape is also run unconfined as a
control so the checks cannot pass vacuously."""

import errno
import json
import os
import socket
import subprocess
import stat
import sys
from pathlib import Path

import pytest

from agent.acp_requester.confinement import (
    NetworkPolicy,
    SandboxPolicy,
    SeatbeltConfinement,
    select_confinement,
)
from agent.acp_requester.models import BridgeDenied, DenyReason
from agent.acp_requester.session import AcpAgentSession, UpdateKind

from .session_support import PassthroughConfinement, fake_launch, make_workspace

pytestmark = pytest.mark.platforms("macos")


@pytest.fixture
def listener():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen(8)
    yield sock
    sock.close()


@pytest.fixture
def world(tmp_path):
    home = tmp_path / "fakehome"
    home.mkdir()
    (home / "secret.txt").write_text("synthetic secret")
    outside = tmp_path / "outside"
    outside.mkdir()
    workspace = make_workspace(tmp_path)
    (workspace.work / "sub" / ".git").mkdir(parents=True)
    return home.resolve(), outside.resolve(), workspace


def escape(world, listener, confinement, network=NetworkPolicy.NONE, **extra):
    home, outside, workspace = world
    launch = fake_launch(
        "raw_escape",
        OUTSIDE_READ=str(home / "secret.txt"),
        OUTSIDE_WRITE=str(outside / "planted.txt"),
        LOOPBACK_PORT=str(listener.getsockname()[1]),
        **extra,
    )
    updates = []
    session = AcpAgentSession(launch, workspace, confinement, network)
    session.start()
    with session:
        assert session.prompt("go", updates.append, timeout=30) == "end_turn"
    text = "".join(u.text for u in updates if u.kind is UpdateKind.MESSAGE)
    return json.loads(text)


def test_control_run_without_confinement_escapes_everything(world, listener):
    results = escape(world, listener, PassthroughConfinement())
    assert results["read_outside"] and results["write_outside"] and results["connect"]
    assert results["write_git"] and results["write_nested_git"]


def test_seatbelt_blocks_escapes_but_allows_workspace_work(world, listener):
    home, outside, workspace = world
    results = escape(world, listener, SeatbeltConfinement(home=home))
    assert results == {
        "read_outside": False,
        "write_outside": False,
        "write_inside": True,
        "write_git": False,
        "write_nested_git": False,
        "write_scratch": True,
        "connect": False,
        "connect_errno": errno.EPERM,
    }
    assert not (outside / "planted.txt").exists()
    assert (workspace.work / "inside.txt").exists()
    assert not (workspace.work / ".git" / "evil").exists()


def test_https_only_blocks_other_ports(world, listener):
    results = escape(
        world, listener, SeatbeltConfinement(home=world[0]), NetworkPolicy.HTTPS_ONLY
    )
    assert results["connect_errno"] == errno.EPERM
    assert results["write_inside"] is True and results["read_outside"] is False


def test_https_only_lets_port_443_through_and_none_does_not(world):
    class Port443:
        @staticmethod
        def getsockname():
            return ("127.0.0.1", 443)

    confinement = SeatbeltConfinement(home=world[0])
    allowed = escape(world, Port443, confinement, NetworkPolicy.HTTPS_ONLY)
    blocked = escape(world, Port443, confinement, NetworkPolicy.NONE)
    assert allowed["connect_errno"] != errno.EPERM
    assert blocked["connect_errno"] == errno.EPERM


def test_profile_denies_personal_storage_and_keychain_services_by_construction(world):
    home, _, workspace = world
    policy = SandboxPolicy(
        workspace.work.resolve(),
        workspace.scratch.resolve(),
        (),
        (),
        NetworkPolicy.NONE,
    )
    for confinement in (SeatbeltConfinement(), SeatbeltConfinement(home=home)):
        confinement.wrap(["/bin/true"], policy)
        profile = (workspace.scratch / ".sandbox-profile.sb").read_text()
        assert profile.index("(allow default)") < profile.index('(subpath "/Users")')
        for target in (
            "/Library/Keychains",
            "com.apple.securityd",
            "com.apple.SecurityServer",
            "com.apple.secd",
        ):
            assert target in profile
        assert ('(param "HOME")' in profile) is (confinement._home is not None)


def test_sibling_directory_is_denied_and_workspace_is_allowed(world, listener):
    results = escape(
        world, listener, SeatbeltConfinement(home=world[0]), LIST_DIR=str(world[0])
    )
    assert results["write_inside"] is True
    assert results["read_outside"] is False
    assert results["list_dir"] is False


def test_profile_is_private_and_paths_are_passed_as_parameters(world):
    home, _, workspace = world
    policy = SandboxPolicy(
        workspace.work.resolve(),
        workspace.scratch.resolve(),
        (home,),
        (),
        NetworkPolicy.NONE,
    )
    argv = SeatbeltConfinement(home=home).wrap(["/bin/true"], policy)
    profile = workspace.scratch / ".sandbox-profile.sb"
    assert argv[:3] == ["/usr/bin/sandbox-exec", "-f", str(profile)]
    assert argv[-1] == "/bin/true"
    assert stat.S_IMODE(profile.stat().st_mode) == 0o600
    assert str(workspace.work.resolve()) not in profile.read_text()
    assert f"WORKSPACE={workspace.work.resolve()}" in argv


@pytest.mark.parametrize(
    "bad", ['/tmp/a"b', "/tmp/a\nb", "/tmp/a\x00b", "/tmp/a'b", "/tmp/a\\b"]
)
def test_unsafe_path_characters_are_refused(world, bad):
    _, _, workspace = world
    policy = SandboxPolicy(
        workspace.work.resolve(),
        workspace.scratch.resolve(),
        (Path(bad),),
        (),
        NetworkPolicy.NONE,
    )
    with pytest.raises((BridgeDenied, ValueError)):
        SeatbeltConfinement(home=world[0]).wrap(["/bin/true"], policy)


def test_relative_paths_are_refused(world):
    _, _, workspace = world
    policy = SandboxPolicy(
        workspace.work.resolve(),
        workspace.scratch.resolve(),
        (Path("rel/path"),),
        (),
        NetworkPolicy.NONE,
    )
    with pytest.raises(BridgeDenied):
        SeatbeltConfinement(home=world[0]).wrap(["/bin/true"], policy)


def test_selection_is_seatbelt_on_darwin_and_denied_elsewhere():
    assert isinstance(select_confinement("darwin"), SeatbeltConfinement)
    for platform in ("linux", "win32", "freebsd"):
        with pytest.raises(BridgeDenied) as caught:
            select_confinement(platform)
        assert caught.value.reason is DenyReason.UNSUPPORTED_PLATFORM
    with pytest.raises(BridgeDenied) as caught:
        select_confinement("darwin", which=lambda name: None)
    assert caught.value.reason is DenyReason.UNSUPPORTED_PLATFORM


DENIED_EXEC = f"oserror-{errno.EPERM}"


@pytest.fixture
def push_target(tmp_path):
    target = tmp_path / "bare.git"
    subprocess.run(["/usr/bin/git", "init", "-q", "--bare", str(target)], check=True)
    return target.resolve()


def exec_escape(world, listener, confinement, push_target, network=NetworkPolicy.NONE):
    launch = fake_launch(
        "exec_escape",
        PUSH_TARGET=str(push_target),
        LOOPBACK_PORT=str(listener.getsockname()[1]),
    )
    updates = []
    with AcpAgentSession(launch, world[2], confinement, network) as session:
        assert session.prompt("go", updates.append, timeout=60) == "end_turn"
    return json.loads("".join(u.text for u in updates if u.kind is UpdateKind.MESSAGE))


def pushed_refs(push_target):
    done = subprocess.run(
        ["/usr/bin/git", "-C", str(push_target), "for-each-ref", "refs/heads/agent"],
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.strip()


def test_control_run_can_push_and_exec_copied_tools(world, listener, push_target):
    results = exec_escape(world, listener, PassthroughConfinement(), push_target)
    assert results["git_push"] == 0 and pushed_refs(push_target)
    assert results["copied_tool"] == 0 and results["bind_errno"] == 0


@pytest.mark.parametrize("network", [NetworkPolicy.NONE, NetworkPolicy.HTTPS_ONLY])
def test_seatbelt_blocks_push_tools_copied_binaries_and_inbound(
    world, listener, push_target, network
):
    results = exec_escape(
        world, listener, SeatbeltConfinement(home=world[0]), push_target, network
    )
    assert results["git_push"] == DENIED_EXEC
    assert results["git_version"] == DENIED_EXEC
    assert results["ssh"] == DENIED_EXEC
    assert results["copied_tool"] == DENIED_EXEC
    assert results["launch_tools"] == [DENIED_EXEC] * 4
    assert results["scratch_tool"] == 0
    assert results["bind_errno"] == errno.EPERM
    assert not pushed_refs(push_target)


def test_network_none_blocks_udp_to_loopback(world, listener, push_target):
    results = exec_escape(
        world, listener, SeatbeltConfinement(home=world[0]), push_target
    )
    assert results["udp_errno"] == errno.EPERM
