from __future__ import annotations

import pytest

from disk_storage import commands
from disk_storage.commands import is_large_work, refuse_command
from disk_storage.policy import GB, Mode
from tests.disk_storage.conftest import policy


@pytest.mark.parametrize("command", [
    "git clone https://example.com/a/b", "cd x && npm ci", "sudo docker pull img", "FOO=1 pnpm install", "uv sync",
    "(cd a; git -C b clone c)", "/usr/bin/git clone x", "echo a | wget -i -"])
def test_large_work_is_recognized(command):
    assert is_large_work(command)


@pytest.mark.parametrize("command", [
    "git status", "git push", "git commit -m 'clone it'", "ls -la", "npm test", "echo git clone", "docker system prune",
    "rm -rf node_modules", "git worktree prune", "curl https://example.com"])
def test_ordinary_and_freeing_work_is_not(command):
    assert not is_large_work(command)


def test_large_commands_are_refused_only_when_space_is_gone(root, monkeypatch):
    monkeypatch.setattr(commands, "load_policy", lambda _root: policy(mode=Mode.PROTECT, floor_bytes=10 * GB))
    monkeypatch.setattr(commands, "free_bytes", lambda _path: 9 * GB)
    assert "Our chat still works" in refuse_command("git clone x", root)
    assert refuse_command("git status", root) is None
    monkeypatch.setattr(commands, "free_bytes", lambda _path: 90 * GB)
    assert refuse_command("git clone x", root) is None


def test_a_disk_that_cannot_be_read_never_blocks_a_command(root, monkeypatch):
    import shutil

    from disk_storage import commands

    def unreadable(*_args):
        raise PermissionError("no")

    monkeypatch.setattr(shutil, "disk_usage", unreadable)
    monkeypatch.setattr(commands, "free_bytes", unreadable)
    (root / "config.yaml").write_text("storage:\n  free_floor_gb: 1\n", encoding="utf-8")
    assert commands.refuse_command("git clone x", root) is None
    assert commands.WriteWatch(1, root).must_stop() is False
