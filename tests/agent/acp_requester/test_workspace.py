"""Failure cases first: task id or ref that escapes or injects a git option; clone that keeps a
push target; credentials reaching the agent; snapshot that differs run to run or misses binary and
untracked files; cleanup that follows a symlink out of the root; checkpoint readable by others."""

import hashlib
import os
import stat

import pytest

from agent.acp_requester.models import BridgeDenied, DenyReason
from agent.acp_requester.workspace import SessionWorkspace

from .session_support import make_repo, make_workspace, run_git


def test_clone_has_no_remotes_and_pins_the_base(tmp_path):
    repo = make_repo(tmp_path / "repo")
    run_git(repo, "remote", "add", "origin", "https://example.invalid/x.git")
    base = run_git(repo, "rev-parse", "HEAD")
    (repo / "later.txt").write_text("later")
    run_git(repo, "add", "-A")
    run_git(repo, "commit", "-q", "-m", "later")
    root = tmp_path / "root"
    root.mkdir()

    workspace = SessionWorkspace.create(repo, base, root, "t1")

    assert run_git(workspace.work, "remote") == ""
    assert workspace.base_sha == base
    assert run_git(workspace.work, "rev-parse", "HEAD") == base
    assert not (workspace.work / "later.txt").exists()
    hooks = run_git(workspace.work, "config", "core.hooksPath")
    assert os.listdir(hooks) == []


@pytest.mark.parametrize(
    "task_id", ["../escape", "a/b", "", ".hidden", "x" * 200, "a\nb"]
)
def test_bad_task_id_is_denied(tmp_path, task_id):
    repo = make_repo(tmp_path / "repo")
    root = tmp_path / "root"
    root.mkdir()
    with pytest.raises(BridgeDenied) as caught:
        SessionWorkspace.create(repo, "main", root, task_id)
    assert caught.value.reason in (
        DenyReason.MALFORMED,
        DenyReason.PATH_OUTSIDE_WORKSPACE,
    )


def test_option_like_ref_is_not_executed(tmp_path):
    repo = make_repo(tmp_path / "repo")
    root = tmp_path / "root"
    root.mkdir()
    marker = tmp_path / "pwned"
    for ref in (f"--upload-pack=touch {marker}", "no-such-branch", "-h"):
        with pytest.raises(BridgeDenied) as caught:
            SessionWorkspace.create(repo, ref, root, "t1")
        assert caught.value.reason is DenyReason.MALFORMED
    assert not marker.exists()
    assert not (root / "t1").exists()


def test_task_directory_reuse_and_symlinked_task_are_denied(tmp_path):
    workspace = make_workspace(tmp_path)
    with pytest.raises(BridgeDenied):
        SessionWorkspace.create(tmp_path / "repo", "main", workspace.root, "task1")
    outside = tmp_path / "outside"
    outside.mkdir()
    (workspace.root / "linked").symlink_to(outside)
    with pytest.raises(BridgeDenied) as caught:
        SessionWorkspace.create(tmp_path / "repo", "main", workspace.root, "linked")
    assert caught.value.reason is DenyReason.PATH_OUTSIDE_WORKSPACE


def test_snapshot_is_deterministic_and_captures_everything(tmp_path):
    workspace = make_workspace(tmp_path)
    assert workspace.snapshot().patch == b""
    (workspace.work / "seed.txt").write_text("seed\nmore\n")
    (workspace.work / "untracked.txt").write_text("new\n")
    (workspace.work / "blob.bin").write_bytes(bytes(range(256)) * 4)
    (workspace.work / "dir").mkdir()
    (workspace.work / "dir" / "deep.txt").write_text("deep\n")

    first = workspace.snapshot()
    second = workspace.snapshot()

    assert first == second
    assert first.sha256 == hashlib.sha256(first.patch).hexdigest()
    assert (first.files, first.insertions, first.deletions) == (4, 3, 0)
    assert b"GIT binary patch" in first.patch
    for name in (b"untracked.txt", b"dir/deep.txt", b"blob.bin"):
        assert name in first.patch
    assert first.base_sha == workspace.base_sha


def test_identical_content_in_two_workspaces_gives_the_same_patch(tmp_path):
    first = make_workspace(tmp_path, "one")
    second = make_workspace(tmp_path, "two")
    for workspace in (first, second):
        (workspace.work / "a.txt").write_text("same\n")
    assert first.snapshot().sha256 == second.snapshot().sha256


def test_agent_cannot_retarget_git_through_attributes_or_hooks(tmp_path):
    workspace = make_workspace(tmp_path)
    marker = tmp_path / "ran"
    (workspace.work / ".gitattributes").write_text("* filter=evil diff=evil\n")
    (workspace.work / "f.txt").write_text("x\n")
    hook = workspace.work / ".git" / "hooks"
    hook.mkdir(exist_ok=True)
    (hook / "pre-commit").write_text(f"#!/bin/sh\ntouch {marker}\n")
    (hook / "pre-commit").chmod(0o755)
    workspace.snapshot()
    assert not marker.exists()


def test_agent_env_is_minimal_and_credential_free(tmp_path, monkeypatch):
    for name in (
        "GITHUB_TOKEN",
        "GH_TOKEN",
        "SSH_AUTH_SOCK",
        "GIT_ASKPASS",
        "GITLAB_TOKEN",
    ):
        monkeypatch.setenv(name, "fake")
    workspace = make_workspace(tmp_path)

    env = workspace.agent_env({"OPENCODE_AUTH": "local-login"})

    assert env["HOME"] == str(workspace.home)
    assert env["TMPDIR"] == str(workspace.scratch)
    assert env["GIT_CONFIG_GLOBAL"] == os.devnull
    assert env["GIT_TERMINAL_PROMPT"] == "0"
    assert env["OPENCODE_AUTH"] == "local-login"
    assert set(env) == {
        "PATH",
        "HOME",
        "TMPDIR",
        "LANG",
        "GIT_CONFIG_GLOBAL",
        "GIT_CONFIG_SYSTEM",
        "GIT_TERMINAL_PROMPT",
        "OPENCODE_AUTH",
    }


@pytest.mark.parametrize(
    "name",
    [
        "GITHUB_TOKEN",
        "GH_TOKEN",
        "gitlab_token",
        "GITLAB_PRIVATE",
        "SSH_AUTH_SOCK",
        "GIT_ASKPASS",
        "SSH_ASKPASS",
        "PATH",
        "HOME",
        "TMPDIR",
        "bad name",
        "1X",
    ],
)
def test_allow_list_refuses_credential_and_reserved_names(tmp_path, name):
    workspace = make_workspace(tmp_path)
    with pytest.raises(BridgeDenied):
        workspace.agent_env({name: "v"})


def test_cleanup_removes_task_but_keeps_checkpoints_unless_asked(tmp_path):
    workspace = make_workspace(tmp_path)
    (workspace.work / "seed.txt").write_text("changed\n")
    workspace.checkpoint("c1")
    locked = workspace.work / "locked"
    locked.mkdir()
    (locked / "f").write_text("x")
    locked.chmod(0o500)

    workspace.cleanup()
    assert sorted(p.name for p in workspace.task_dir.iterdir()) == ["checkpoints"]
    workspace.cleanup(remove_checkpoints=True)
    assert not workspace.task_dir.exists()
    workspace.cleanup(remove_checkpoints=True)


def test_cleanup_never_follows_symlinks_out_of_the_root(tmp_path):
    workspace = make_workspace(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "precious.txt").write_text("keep")
    (workspace.work / "link").symlink_to(outside)
    (workspace.scratch / "filelink").symlink_to(outside / "precious.txt")

    workspace.cleanup(remove_checkpoints=True)

    assert (outside / "precious.txt").read_text() == "keep"
    assert not workspace.task_dir.exists()


def test_cleanup_refuses_a_task_directory_swapped_for_a_symlink(tmp_path):
    workspace = make_workspace(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "precious.txt").write_text("keep")
    workspace.cleanup(remove_checkpoints=True)
    workspace.task_dir.symlink_to(outside)
    with pytest.raises(BridgeDenied) as caught:
        workspace.cleanup(remove_checkpoints=True)
    assert caught.value.reason is DenyReason.PATH_OUTSIDE_WORKSPACE
    assert (outside / "precious.txt").exists()


def test_checkpoint_is_private_atomic_and_local(tmp_path):
    workspace = make_workspace(tmp_path)
    (workspace.work / "a.txt").write_text("a\n")

    patch_path = workspace.checkpoint("step-1")

    manifest = workspace.checkpoints / "step-1.json"
    assert stat.S_IMODE(patch_path.stat().st_mode) == 0o600
    assert stat.S_IMODE(manifest.stat().st_mode) == 0o600
    assert patch_path.read_bytes() == workspace.snapshot().patch
    assert b'"base_sha"' in manifest.read_bytes()
    assert not [p for p in workspace.checkpoints.iterdir() if p.name.endswith(".tmp")]
    with pytest.raises(BridgeDenied):
        workspace.checkpoint("../escape")
