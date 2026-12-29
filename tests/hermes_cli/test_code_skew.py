"""Tests for gateway code-skew detection (stale-checkout guard).

Companion to ``tests/test_stale_utils_module_import.py``: that test proves the
crash; these prove the guard that turns it into a clear "restart the gateway"
message before a model switch can hit it.
"""

import asyncio
import subprocess
from types import SimpleNamespace

import pytest

from gateway import code_skew
from gateway.listener.control import replace_listener_verb


@pytest.fixture(autouse=True)
def _reset_boot_fingerprint(monkeypatch):
    """Each test starts with no recorded boot fingerprint."""
    monkeypatch.setattr(code_skew, "_boot_fingerprint", None)
    monkeypatch.setattr(code_skew, "_listener_only_fingerprint", None, raising=False)


class TestDetectCodeSkew:
    def test_no_boot_fingerprint_means_no_skew(self, monkeypatch):
        # Nothing recorded (e.g. non-git install) -> never a false positive.
        monkeypatch.setattr(code_skew, "_fingerprint", lambda: "git:refs/heads/main:def456")
        assert code_skew.detect_code_skew() is None


    def test_drift_is_detected_with_short_revs(self, monkeypatch):
        monkeypatch.setattr(code_skew, "_fingerprint", lambda: "git:refs/heads/main:abc1234567890")
        code_skew.record_boot_fingerprint()

        monkeypatch.setattr(code_skew, "_fingerprint", lambda: "git:refs/heads/main:def4567890123")
        skew = code_skew.detect_code_skew()
        assert skew == ("abc1234567", "def4567890")




class TestShort:

    def test_keeps_unresolved_marker(self):
        assert code_skew._short("git:refs/heads/main:unresolved") == "unresolved"



class TestModelSwitchSkewGuard:

    def test_guard_message_names_revs_and_restart(self, monkeypatch):
        from gateway import slash_commands_model as slash_commands

        monkeypatch.setattr(code_skew, "detect_code_skew", lambda: ("abc1234567", "def4567890"))
        msg = slash_commands._model_switch_skew_guard()
        assert msg is not None
        assert "abc1234567" in msg
        assert "def4567890" in msg
        assert "hermes gateway restart" in msg


_ACCEPT = "gateway/listener/accept.py"
# What ``git diff-tree -r -z`` prints for one edited file, with the NULs as ``printf`` escapes.
_RECORD = f":100644 100644 {'a' * 40} {'b' * 40} M\\0{_ACCEPT}\\0"


def _commit(repo, files, *, links=None) -> str:
    """Commit *files* (``None`` deletes) and *links* on the checked-out branch; the new HEAD."""
    for rel, text in files.items():
        path = repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.unlink(missing_ok=True)
        if text is not None:
            path.write_text(text, encoding="utf-8")
    for rel, target in (links or {}).items():
        (repo / rel).unlink(missing_ok=True)
        (repo / rel).symlink_to(target)
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "move"], check=True)
    return subprocess.run([*git, "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def booted_checkout(tmp_path, monkeypatch):
    """A git checkout this process booted from."""
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    _commit(repo, {_ACCEPT: "V = 1\n", "agent/turn.py": "V = 1\n"})
    monkeypatch.setattr(code_skew, "_PROJECT_ROOT", repo)
    code_skew.record_boot_fingerprint()
    return repo


def _replace_listener(*, fails: bool = False, meanwhile=lambda: None) -> None:
    """Send one ``replace-listener`` through the gateway's own control handler."""
    async def replace(expected_pid):
        meanwhile()
        if fails:
            raise RuntimeError("Webapp acceptor failed its startup handshake")
        return expected_pid + 1

    runner = SimpleNamespace(
        session_runtime_descriptor={"instance_id": "i1", "state": "ready"},
        session_api=SimpleNamespace(acceptor=SimpleNamespace(pid=41, replace=replace)))

    async def drive():
        handler = replace_listener_verb(runner, asyncio.get_running_loop())
        return await asyncio.to_thread(handler, {"instance_id": "i1", "listener_pid": 41}, None)

    if fails:
        with pytest.raises(RuntimeError, match="startup handshake"):
            asyncio.run(drive())
    else:
        assert asyncio.run(drive())["listener_pid"] == 42


class TestListenerOnlyMove:
    """A live listener swap leaves the gateway on its boot commit for good: nothing restarts it, so
    a skew it kept reporting would block model selection until someone restarted it by hand. Only
    ``accept.py`` may differ, because the acceptor child runs that file and the gateway never imports it."""

    def test_model_selection_works_after_the_swap_until_an_ordinary_update(self, booted_checkout, monkeypatch):
        from gateway import slash_commands_model
        from tui_gateway import server

        monkeypatch.setattr("hermes_cli.inventory.build_model_options_payload", lambda *a, **k: {"providers": []})

        def surfaces() -> tuple:
            return (slash_commands_model._model_switch_skew_guard() is None,
                    server._methods["model.options"]("rid", {}).get("error", {}).get("code"))

        works, refuses = (True, None), (False, 5098)
        assert surfaces() == works
        _commit(booted_checkout, {_ACCEPT: "V = 2\n"})
        assert surfaces() == refuses, "the move alone proves nothing: the old acceptor still runs"
        _replace_listener()
        assert surfaces() == works
        _commit(booted_checkout, {"agent/turn.py": "V = 2\n"})
        assert surfaces() == refuses
        _replace_listener()
        assert surfaces() == refuses, "swapping the listener again does not reload agent/turn.py"

    def test_consecutive_listener_only_updates_stay_compatible(self, booted_checkout):
        for version in (2, 3):
            _commit(booted_checkout, {_ACCEPT: f"V = {version}\n"})
            assert code_skew.detect_code_skew() is not None
            _replace_listener()
            assert code_skew.detect_code_skew() is None

    def test_failed_replacement_keeps_the_skew(self, booted_checkout):
        _commit(booted_checkout, {_ACCEPT: "V = 2\n"})
        _replace_listener(fails=True)
        assert code_skew.detect_code_skew() is not None

    def test_a_move_that_lands_during_the_replacement_keeps_the_skew(self, booted_checkout):
        _replace_listener(meanwhile=lambda: _commit(booted_checkout, {_ACCEPT: "V = 2\n"}))
        assert code_skew.detect_code_skew() is not None, "the new acceptor may still run the old script"

    @pytest.mark.parametrize("files, links", [
        ({_ACCEPT: "V = 2\n", "agent/turn.py": "V = 2\n"}, None),
        ({_ACCEPT: "V = 2\n", "agent/added.py": ""}, None),
        ({"agent/turn.py": "V = 2\n"}, None),
        ({_ACCEPT: None}, None),
        ({}, {_ACCEPT: "/etc/hosts"}),
    ], ids=["also-changed", "also-added", "acceptor-untouched", "acceptor-deleted", "acceptor-symlinked"])
    def test_any_other_move_keeps_the_skew(self, booted_checkout, files, links):
        _commit(booted_checkout, files, links=links)
        _replace_listener()
        assert code_skew.detect_code_skew() is not None

    def test_another_branch_keeps_the_skew(self, booted_checkout):
        subprocess.run(["git", "-C", str(booted_checkout), "checkout", "-q", "-b", "other"], check=True)
        _commit(booted_checkout, {_ACCEPT: "V = 2\n"})
        _replace_listener()
        assert code_skew.detect_code_skew() is not None

    @pytest.mark.parametrize("git_script, proven", [
        (f"printf '{_RECORD}'", True),
        (None, False),
        ("exit 128", False),
        ("exec sleep 60", False),
        ("exit 0", False),
        (f"printf '{_RECORD}'; exit 1", False),
        (f"printf '{_RECORD[:-2]}'", False),
        (f"printf '{_RECORD}:100644'", False),
        (f"printf 'garbage 100644\\0{_ACCEPT}\\0'", False),
        (f"printf '{_RECORD.replace('a' * 40, 'a')}'", False),
        (f"printf '{_RECORD.replace('a' * 40, 'a' * 41)}'", False),
        (f"printf '{_RECORD.replace('a' * 40, 'a' * 64)}'", False),
        (f"printf '{_RECORD.replace('a' * 40, 'a' * 64).replace('b' * 40, 'b' * 64)}'", False),
    ], ids=["one-edit", "no-git", "git-fails", "git-hangs", "empty", "answers-then-fails", "truncated",
            "trailing-record", "garbage-header", "short-object-id", "long-object-id", "mixed-object-ids",
            "other-object-format"])
    @pytest.mark.platforms("posix")
    def test_only_a_whole_git_answer_clears_the_skew(self, booted_checkout, tmp_path, monkeypatch, git_script, proven):
        _commit(booted_checkout, {_ACCEPT: "V = 2\n"})
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        if git_script is not None:
            (bin_dir / "git").write_text(f"#!/bin/sh\n{git_script}\n", encoding="utf-8")
            (bin_dir / "git").chmod(0o755)
        if git_script == "exec sleep 60":
            monkeypatch.setattr(code_skew, "_GIT_TIMEOUT_S", 0.5)
        monkeypatch.setenv("PATH", str(bin_dir) if git_script is None else f"{bin_dir}:/usr/bin:/bin")
        _replace_listener()
        assert (code_skew.detect_code_skew() is None) is proven
