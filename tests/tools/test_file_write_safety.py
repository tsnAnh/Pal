"""Tests for file write safety and HERMES_WRITE_SAFE_ROOT sandboxing.

Based on PR #1085 by ismoilh (salvaged).
"""

import os
from pathlib import Path

import pytest

from agent.file_safety import is_write_denied as _is_write_denied


class TestStaticDenyList:
    """Basic sanity checks for the static write deny list."""

    def test_temp_file_not_denied_by_default(self, tmp_path: Path):
        target = tmp_path / "regular.txt"
        assert _is_write_denied(str(target)) is False


    def test_etc_shadow_is_denied(self):
        assert _is_write_denied("/etc/shadow") is True


class TestSshConfigAndShellRcWrites:
    """~/.ssh/config and login shell rc files are plain writes; private keys stay hard-denied."""

    def test_ssh_config_is_not_denied(self):
        from agent.file_safety import get_write_denied_error, is_write_denied

        assert is_write_denied(os.path.expanduser("~/.ssh/config")) is False
        assert get_write_denied_error(os.path.expanduser("~/.ssh/config")) is None

    def test_private_keys_still_hard_denied(self):
        from agent.file_safety import is_write_denied

        for name in ("id_rsa", "id_ed25519", "authorized_keys"):
            assert is_write_denied(os.path.expanduser(f"~/.ssh/{name}")) is True, name

    def test_other_ssh_dir_files_still_hard_denied(self):
        from agent.file_safety import is_write_denied

        assert is_write_denied(os.path.expanduser("~/.ssh/id_rsa.pub")) is True
        assert is_write_denied(os.path.expanduser("~/.ssh/secret_key")) is True

    def test_shell_rc_not_denied(self):
        from agent.file_safety import is_write_denied

        assert is_write_denied(os.path.expanduser("~/.bashrc")) is False


class TestSafeWriteRoot:
    """HERMES_WRITE_SAFE_ROOT should sandbox writes to a specific subtree."""

    def test_writes_inside_safe_root_are_allowed(self, tmp_path: Path, monkeypatch):
        safe_root = tmp_path / "workspace"
        child = safe_root / "subdir" / "file.txt"
        os.makedirs(child.parent, exist_ok=True)

        monkeypatch.setenv("HERMES_WRITE_SAFE_ROOT", str(safe_root))
        assert _is_write_denied(str(child)) is False


    def test_safe_root_with_tilde_expansion(self, tmp_path: Path, monkeypatch):
        """~ in HERMES_WRITE_SAFE_ROOT should be expanded."""
        # Use a real subdirectory of tmp_path so we can test tilde-style paths
        safe_root = tmp_path / "workspace"
        inside = safe_root / "file.txt"
        os.makedirs(safe_root, exist_ok=True)

        monkeypatch.setenv("HERMES_WRITE_SAFE_ROOT", str(safe_root))
        assert _is_write_denied(str(inside)) is False

    def test_safe_root_does_not_override_static_deny(self, tmp_path: Path, monkeypatch):
        """Even if a static-denied path is inside the safe root, it's still denied."""
        # Point safe root at home to include ~/.ssh
        monkeypatch.setenv("HERMES_WRITE_SAFE_ROOT", os.path.expanduser("~"))
        assert _is_write_denied(os.path.expanduser("~/.ssh/id_rsa")) is True


class TestMultipleSafeWriteRoots:
    """HERMES_WRITE_SAFE_ROOT with multiple colon-separated directories."""

    def test_write_inside_first_root_allowed(self, tmp_path: Path, monkeypatch):
        root_a = tmp_path / "workspace_a"
        root_b = tmp_path / "workspace_b"
        child = root_a / "subdir" / "file.txt"
        os.makedirs(child.parent, exist_ok=True)
        os.makedirs(root_b, exist_ok=True)

        monkeypatch.setenv("HERMES_WRITE_SAFE_ROOT", f"{root_a}{os.pathsep}{root_b}")
        assert _is_write_denied(str(child)) is False


    def test_trailing_separator_ignored(self, tmp_path: Path, monkeypatch):
        root = tmp_path / "workspace"
        inside = root / "file.txt"
        os.makedirs(root, exist_ok=True)

        monkeypatch.setenv("HERMES_WRITE_SAFE_ROOT", f"{root}{os.pathsep}")
        assert _is_write_denied(str(inside)) is False


    def test_static_deny_still_wins_with_multiple_roots(self, tmp_path: Path, monkeypatch):
        """Static deny list takes priority even when multiple safe roots include home."""
        root = tmp_path / "workspace"
        os.makedirs(root, exist_ok=True)

        monkeypatch.setenv(
            "HERMES_WRITE_SAFE_ROOT",
            f"{root}{os.pathsep}{os.path.expanduser('~')}",
        )
        assert _is_write_denied(os.path.expanduser("~/.ssh/id_rsa")) is True

    def test_duplicate_roots_deduplicated(self, tmp_path: Path, monkeypatch):
        root = tmp_path / "workspace"
        inside = root / "file.txt"
        os.makedirs(root, exist_ok=True)

        monkeypatch.setenv(
            "HERMES_WRITE_SAFE_ROOT",
            f"{root}{os.pathsep}{root}",
        )
        assert _is_write_denied(str(inside)) is False


class TestGetWriteDeniedError:
    """get_write_denied_error() should distinguish credential vs safe-root blocks."""

    def test_credential_path_message(self):
        from agent.file_safety import get_write_denied_error

        err = get_write_denied_error(os.path.expanduser("~/.ssh/id_rsa"))
        assert err is not None
        assert "protected system/credential file" in err
        assert "HERMES_WRITE_SAFE_ROOT" not in err

    def test_safe_root_message(self, tmp_path: Path, monkeypatch):
        from agent.file_safety import get_write_denied_error

        safe_root = tmp_path / "workspace"
        outside = tmp_path / "outside.txt"
        os.makedirs(safe_root, exist_ok=True)

        monkeypatch.setenv("HERMES_WRITE_SAFE_ROOT", str(safe_root))
        err = get_write_denied_error(str(outside))
        assert err is not None
        assert "outside HERMES_WRITE_SAFE_ROOT" in err
        assert str(safe_root) in err
        assert "protected system/credential file" not in err

    def test_allowed_path_returns_none(self, tmp_path: Path):
        from agent.file_safety import get_write_denied_error

        target = tmp_path / "ok.txt"
        assert get_write_denied_error(str(target)) is None


class TestSafeRootDenialMessageIntegration:
    """Regression tests verifying that file-tools surface the correct denial
    message when HERMES_WRITE_SAFE_ROOT blocks a path.

    Prior to this fix, ALL write denials returned the same "protected
    system/credential file" message regardless of root cause.  These tests
    exercise the actual write_file / patch_replace code path, not just
    the get_write_denied_error() helper in isolation.
    """

    @pytest.fixture
    def ops(self, tmp_path: Path):
        from terminal_backends.local import LocalEnvironment
        from tools.builtin.files.operations import ShellFileOperations
        env = LocalEnvironment(cwd=str(tmp_path))
        return ShellFileOperations(env, cwd=str(tmp_path))

    def test_write_file_safe_root_outside_shows_safe_root_message(
        self, ops, tmp_path: Path, monkeypatch
    ):
        safe_root = tmp_path / "workspace"
        safe_root.mkdir()
        outside = tmp_path / "other" / "file.txt"
        outside.parent.mkdir()
        monkeypatch.setenv("HERMES_WRITE_SAFE_ROOT", str(safe_root))

        res = ops.write_file(str(outside), "content")
        assert res.error is not None
        assert "outside HERMES_WRITE_SAFE_ROOT" in res.error
        assert str(safe_root) in res.error
        assert "credential" not in res.error
        assert not outside.exists()


    def test_write_file_credential_path_shows_credential_message(
        self, ops, tmp_path: Path
    ):
        res = ops.write_file("/etc/shadow", "content")
        assert res.error is not None
        assert "protected system/credential file" in res.error
        assert "outside" not in res.error

    def test_write_file_allowed_path_returns_no_error(
        self, ops, tmp_path: Path, monkeypatch
    ):
        safe_root = tmp_path / "workspace"
        safe_root.mkdir()
        inside = safe_root / "file.txt"
        monkeypatch.setenv("HERMES_WRITE_SAFE_ROOT", str(safe_root))

        res = ops.write_file(str(inside), "content")
        assert res.error is None
        assert inside.read_text(encoding="utf-8") == "content"


class TestCheckSensitivePathMacOSBypass:
    """Verify _check_sensitive_path blocks /private/etc paths (issue #8734)."""

    @pytest.mark.platforms("linux")
    def test_etc_hosts_blocked(self):
        from tools.builtin.files.guards import _check_sensitive_path
        assert _check_sensitive_path("/etc/hosts") is not None

    @pytest.mark.platforms("linux")
    def test_private_etc_hosts_blocked(self):
        from tools.builtin.files.guards import _check_sensitive_path
        assert _check_sensitive_path("/private/etc/hosts") is not None

    @pytest.mark.platforms("linux")
    def test_private_etc_ssh_config_blocked(self):
        from tools.builtin.files.guards import _check_sensitive_path
        assert _check_sensitive_path("/private/etc/ssh/sshd_config") is not None

    @pytest.mark.platforms("linux")
    def test_private_var_blocked(self):
        from tools.builtin.files.guards import _check_sensitive_path
        assert _check_sensitive_path("/private/var/db/something") is not None

    @pytest.mark.platforms("linux")
    def test_boot_still_blocked(self):
        from tools.builtin.files.guards import _check_sensitive_path
        assert _check_sensitive_path("/boot/grub/grub.cfg") is not None

    def test_safe_path_allowed(self):
        from tools.builtin.files.guards import _check_sensitive_path
        assert _check_sensitive_path("/tmp/safe_file.txt") is None


class TestAtomicWrite:
    """write_file / patch land via a temp-file + atomic rename.

    The invariant: a write that fails partway NEVER corrupts the existing
    file, and the swap is a real rename (so a reader either sees the full
    old content or the full new content, never a half-written file). These
    run against a real LocalEnvironment so the actual shell script executes.
    """

    @pytest.fixture
    def ops(self, tmp_path: Path):
        from terminal_backends.local import LocalEnvironment
        from tools.builtin.files.operations import ShellFileOperations
        env = LocalEnvironment(cwd=str(tmp_path))
        return ShellFileOperations(env, cwd=str(tmp_path))

    def test_overwrite_changes_inode(self, ops, tmp_path: Path):
        # A real rename allocates a new inode for the target; an in-place
        # rewrite would keep the same inode. This proves the swap is atomic.
        target = tmp_path / "f.txt"
        target.write_text("v1", encoding="utf-8")
        ino_before = os.stat(target).st_ino
        res = ops.write_file(str(target), "v2 content")
        assert res.error is None, res.error
        assert target.read_text(encoding="utf-8") == "v2 content"
        assert os.stat(target).st_ino != ino_before


    def test_no_temp_file_leaked_on_success(self, ops, tmp_path: Path):
        target = tmp_path / "f.txt"
        ops.write_file(str(target), "hello\n")
        assert [p for p in os.listdir(tmp_path) if ".hermes-tmp" in p] == []


    @pytest.mark.platforms("linux")
    def test_patch_routes_through_atomic_write(self, ops, tmp_path: Path):
        target = tmp_path / "edit.py"
        target.write_text("a = 1\nb = 2\nc = 3\n", encoding="utf-8")
        os.chmod(target, 0o600)
        res = ops.patch_replace(str(target), "b = 2", "b = 22")
        assert res.success, res.error
        assert target.read_text(encoding="utf-8") == "a = 1\nb = 22\nc = 3\n"
        assert (os.stat(target).st_mode & 0o777) == 0o600


class TestBomHandling:
    """UTF-8 BOM is stripped on read and preserved across write/patch.

    A BOM (U+FEFF, bytes EF BB BF) is an invisible leading marker some
    Windows editors prepend. The agent should never see it in read output,
    but a file that had one on disk must keep it after an edit so the byte
    signature is preserved.
    """

    BOM = "\ufeff"

    @pytest.fixture
    def ops(self, tmp_path: Path):
        from terminal_backends.local import LocalEnvironment
        from tools.builtin.files.operations import ShellFileOperations
        env = LocalEnvironment(cwd=str(tmp_path))
        return ShellFileOperations(env, cwd=str(tmp_path))


    def test_read_strips_bom(self, ops, tmp_path: Path):
        target = tmp_path / "bom.py"
        # Write raw bytes with a real UTF-8 BOM prefix.
        target.write_bytes(self.BOM.encode("utf-8") + b"import os\nx = 1\n")
        res = ops.read_file(str(target))
        assert res.error is None, res.error
        # Line 1 content must NOT carry the phantom U+FEFF.
        first_line = res.content.split("\n", 1)[0]
        assert self.BOM not in first_line
        assert first_line.endswith("import os")


    def test_patch_matches_first_line_through_bom(self, ops, tmp_path: Path):
        # The whole point: an edit targeting the BOM-prefixed first line
        # must match cleanly (the matcher sees BOM-stripped content).
        target = tmp_path / "mod.py"
        target.write_bytes(self.BOM.encode("utf-8") + b"import os\nimport sys\n")
        res = ops.patch_replace(str(target), "import os", "import os, json")
        assert res.success, res.error
        raw = target.read_bytes()
        assert raw == self.BOM.encode("utf-8") + b"import os, json\nimport sys\n"

    def test_v4a_update_preserves_bom_real_ops(self, ops, tmp_path: Path):
        # V4A UPDATE path against REAL ShellFileOperations. This is the one
        # provider path whose pre_content is BOM-STRIPPED (read_file_raw
        # strips before _apply_update forwards it), so it regresses if
        # _file_has_bom ever trusts pre_content instead of probing disk.
        # Regression for teknium1's review on PR #55661.
        target = tmp_path / "bom_v4a.py"
        target.write_bytes(self.BOM.encode("utf-8") + b"print('hello')\n")
        patch = (
            "*** Begin Patch\n"
            f"*** Update File: {target}\n"
            "@@\n"
            "-print('hello')\n"
            "+print('world')\n"
            "*** End Patch"
        )
        res = ops.patch_v4a(patch)
        assert res.success, res.error
        raw = target.read_bytes()
        assert raw.startswith(self.BOM.encode("utf-8")), "BOM lost on V4A update"
        assert b"print('world')" in raw


    def test_v4a_update_keeps_terminal_escape_bytes_on_untouched_lines(self, ops, tmp_path: Path):
        # read_file_raw feeds the V4A write-back: every byte on a line the patch never touched
        # survives, including OSC escapes, BEL and literal fence-marker text.
        target = tmp_path / "prompt.sh"
        original = (b'set_title() { printf "\x1b]0;%s\x07" "$1"; }\n'
                    b'beep() { printf "\x07"; }\n'
                    b'SENTINEL = "__HERMES_FENCE_a9f7b3__\x07"  # marker text is file content too\n'
                    b'VERSION=1\n')
        target.write_bytes(original)
        patch = (
            "*** Begin Patch\n"
            f"*** Update File: {target}\n"
            "@@\n"
            "-VERSION=1\n"
            "+VERSION=2\n"
            "*** End Patch"
        )
        res = ops.patch_v4a(patch)
        assert res.success, res.error
        assert target.read_bytes() == original.replace(b"VERSION=1", b"VERSION=2")

    @pytest.mark.parametrize("mode", ["replace", "v4a"])
    def test_edit_keeps_bytes_utf8_cannot_decode_on_untouched_lines(self, ops, tmp_path: Path, mode):
        # Both edit paths write back every line they did not touch, so their source read must be
        # byte-exact: the text transport decodes with errors="replace", which turned this legacy
        # latin-1 byte into U+FFFD on disk. (Past the 1000-byte sample, where V4A reads it as text.)
        target = tmp_path / "legacy.py"
        original = (b"# -*- coding: latin-1 -*-\n" + b"# " + b"x" * 1100 + b"\n"
                    b"name = 'caf\xe9'\n"
                    b"x = 1\n")
        target.write_bytes(original)
        if mode == "replace":
            res = ops.patch_replace(str(target), "x = 1", "x = 2")
        else:
            res = ops.patch_v4a(f"*** Begin Patch\n*** Update File: {target}\n@@\n-x = 1\n+x = 2\n*** End Patch")
        assert res.success, res.error
        assert target.read_bytes() == original.replace(b"x = 1", b"x = 2")
        # The file declares its encoding, so it is valid Python and lints clean.
        lints = res.lint.values() if mode == "v4a" else [res.lint]
        assert [lint["status"] for lint in lints] == ["ok"], res.lint

    @staticmethod
    def _noisy_env():
        """A real shell whose merged stdout carries a connect banner, as remote backends do."""
        from terminal_backends.local import LocalEnvironment

        class Env(LocalEnvironment):
            def execute(self, command, *args, **kwargs):
                result = super().execute(command, *args, **kwargs)
                if isinstance(result, dict):
                    result = dict(result)
                    result["output"] = "TERM\n" + (result.get("output") or "")
                return result
        return Env

    def test_byte_exact_read_fences_backend_stdout_noise(self, tmp_path: Path, monkeypatch):
        # The edit paths write this read straight back, so noise in the backend's merged stdout must
        # never reach the decode. "TERM" is four base64 characters: unfenced it decodes to b"LDL" and
        # lands at the head of the file. Remote backends announce things on connect, so the local
        # native fast path is off here and the base64 transport is what runs.
        from tools.builtin.files.operations import ShellFileOperations
        monkeypatch.setenv("HERMES_NATIVE_FILE_READ", "0")

        target = tmp_path / "conf.txt"
        original = b"HEADER\nVERSION=1\n"
        target.write_bytes(original)
        ops = ShellFileOperations(self._noisy_env()(cwd=str(tmp_path)), cwd=str(tmp_path))

        assert ops._read_exact_bytes(str(target)) == (original, None)
        ops.patch_replace(str(target), "VERSION=1", "VERSION=2")
        assert target.read_bytes() == original.replace(b"VERSION=1", b"VERSION=2")

    def test_binary_admission_sample_fences_backend_stdout_noise(self, tmp_path: Path, monkeypatch):
        # The same transport gap one step EARLIER: _sample_file_bytes is the binary-admission gate
        # in front of the byte-exact read, so backend noise joined onto its base64 decides whether a
        # file is editable at all and what a refusal reports about it. The sample must be the file's
        # own leading bytes, not the backend's banner decoded into them.
        from tools.builtin.files.operations import ShellFileOperations
        monkeypatch.setenv("HERMES_NATIVE_FILE_READ", "0")

        target = tmp_path / "head.bin"
        original = b"\x00\x01\x02binary payload\n"
        target.write_bytes(original)
        ops = ShellFileOperations(self._noisy_env()(cwd=str(tmp_path)), cwd=str(tmp_path))

        assert ops._sample_file_bytes(str(target)) == original

    @staticmethod
    def _env_without(*missing: str):
        """A real shell where only the named BINARIES are absent (busybox, distroless)."""
        import re as _re
        from terminal_backends.local import LocalEnvironment
        stub = "( echo 'sh: not found' >&2; exit 127 )"  # a SUBSHELL: `exit` must not kill the shell

        class Env(LocalEnvironment):
            def execute(self, command, *args, **kwargs):
                for name in missing:
                    command = _re.sub(rf"\b{name} <", f"{stub} <", command)
                    command = _re.sub(rf"\b{name}\b(?! <)", stub, command)
                return super().execute(command, *args, **kwargs)
        return Env

    def test_byte_exact_read_falls_back_to_hex_without_base64(self, tmp_path: Path, monkeypatch):
        # base64 is not on every backend. The sample path already degrades when it is missing
        # (_detect_binary), so the byte-exact read must too, and byte-exactly.
        from tools.builtin.files.operations import ShellFileOperations
        monkeypatch.setenv("HERMES_NATIVE_FILE_READ", "0")
        target = tmp_path / "conf.txt"
        original = b"HEADER\nVERSION=1\n"
        target.write_bytes(original)
        ops = ShellFileOperations(self._env_without("base64")(cwd=str(tmp_path)), cwd=str(tmp_path))

        assert ops._read_exact_bytes(str(target)) == (original, None)
        assert ops.patch_replace(str(target), "VERSION=1", "VERSION=2").success
        assert target.read_bytes() == original.replace(b"VERSION=1", b"VERSION=2")

    def test_add_file_refuses_when_the_read_failed_rather_than_the_path_being_free(
            self, tmp_path: Path, monkeypatch):
        # `Add File` uses read_file_raw's error as its existence check. A backend with no byte
        # transport at all makes that read FAIL, which must not read as "the path is free" —
        # that writes the Add payload over the file the check exists to protect.
        from tools.builtin.files.operations import ShellFileOperations
        monkeypatch.setenv("HERMES_NATIVE_FILE_READ", "0")
        target = tmp_path / "KEEP.txt"
        precious = b"KEEP ME\n"
        target.write_bytes(precious)
        ops = ShellFileOperations(self._env_without("base64", "od")(cwd=str(tmp_path)), cwd=str(tmp_path))

        read = ops.read_file_raw(str(target))
        assert read.error and not read.not_found  # a failed read, NOT an absent path
        res = ops.patch_v4a(f"*** Begin Patch\n*** Add File: {target}\n+clobbered\n*** End Patch")
        assert not res.success
        assert target.read_bytes() == precious

    def test_move_refuses_a_destination_it_could_not_read_before_any_op_applies(
            self, tmp_path: Path, monkeypatch):
        # Validation must keep "the read failed" apart from "the path is absent" for a Move
        # destination too, and the apply must re-check it before `mv` replaces whatever is there.
        from tools.builtin.files.operations import ShellFileOperations
        monkeypatch.setenv("HERMES_NATIVE_FILE_READ", "0")
        dst = tmp_path / "dst.txt"
        dst.write_bytes(b"PRECIOUS DESTINATION\n")
        ops = ShellFileOperations(self._env_without("base64", "od")(cwd=str(tmp_path)), cwd=str(tmp_path))

        res = ops.patch_v4a(
            "*** Begin Patch\n"
            f"*** Add File: {tmp_path / 'new-src.txt'}\n+SOURCE\n"
            f"*** Move File: {tmp_path / 'new-src.txt'} -> {dst}\n"
            "*** End Patch")
        assert not res.success
        assert dst.read_bytes() == b"PRECIOUS DESTINATION\n"
        assert not (tmp_path / "new-src.txt").exists()

    @pytest.mark.parametrize("transport,noise", [("base64", "TERM"), ("od", "4c 44")])
    def test_output_inside_the_byte_exact_read_never_reaches_a_write(
            self, tmp_path: Path, monkeypatch, transport, noise):
        # The fence drops noise around the read, not noise printed WHILE it runs: a BASH_ENV DEBUG
        # hook firing for the transport command alone puts text inside the payload that still
        # decodes ("TERM" is b"LDL"; "4c 44" is hex). Such a read must fail, and no edit may write.
        from tools.builtin.files.operations import ShellFileOperations
        monkeypatch.setenv("HERMES_NATIVE_FILE_READ", "0")
        hook = tmp_path / "hook.sh"
        hook.write_text(f"trap '[[ $BASH_COMMAND == {transport}* ]] && echo \"{noise}\"' DEBUG\n")
        target = tmp_path / "conf.txt"
        original = b"HEADER\nVERSION=1\n"
        target.write_bytes(original)
        missing = ("base64",) if transport == "od" else ()
        env = self._env_without(*missing)(cwd=str(tmp_path), env={"BASH_ENV": str(hook)})
        ops = ShellFileOperations(env, cwd=str(tmp_path))

        assert ops._read_exact_bytes(str(target))[0] is None
        assert not ops.patch_replace(str(target), "VERSION=1", "VERSION=2").success
        assert not ops.patch_v4a(
            f"*** Begin Patch\n*** Update File: {target}\n@@\n-VERSION=1\n+VERSION=2\n*** End Patch").success
        assert target.read_bytes() == original

    @pytest.mark.parametrize("op", ["add", "move"])
    def test_a_dangling_symlink_destination_is_occupied(self, ops, tmp_path: Path, op):
        # `[ -f ]` and `[ -e ]` follow the link, so a dangling one read as an absent path: Add
        # followed it and created its target, Move replaced the link. The entry is there.
        link = tmp_path / "link.txt"
        link.symlink_to(tmp_path / "gone.txt")
        (tmp_path / "src.txt").write_bytes(b"SOURCE\n")
        body = (f"*** Add File: {link}\n+X\n" if op == "add"
                else f"*** Move File: {tmp_path / 'src.txt'} -> {link}\n")
        res = ops.patch_v4a(f"*** Begin Patch\n{body}*** End Patch")
        assert not res.success
        assert link.is_symlink() and os.readlink(link) == str(tmp_path / "gone.txt")
        assert not (tmp_path / "gone.txt").exists()
        assert (tmp_path / "src.txt").read_bytes() == b"SOURCE\n"

    @pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="POSIX only: needs os.mkfifo and SIGALRM")
    def test_native_byte_exact_read_never_opens_a_non_regular_file(self, tmp_path: Path, monkeypatch):
        # The native fast path bypasses the backend timeout, so a blocking open there hangs the
        # thread with nothing to interrupt it. The shell path below has a timeout and is allowed
        # to take a FIFO; the native path must hand it over instead of opening it. Stubbing the
        # shell read keeps this about the native branch: if it opens the FIFO the test hangs.
        import signal
        from tools.builtin.files.operations import ExecuteResult, ShellFileOperations
        from terminal_backends.local import LocalEnvironment
        fifo = tmp_path / "pipe"
        os.mkfifo(fifo)  # no writer: a blocking open never returns
        ops = ShellFileOperations(LocalEnvironment(cwd=str(tmp_path)), cwd=str(tmp_path))
        monkeypatch.setattr(ops, "_fenced_read",
                            lambda *a, **k: (None, None, ExecuteResult(stdout="handed to the shell", exit_code=1)))

        def _bail(*_args):
            raise TimeoutError("the native read opened a FIFO and blocked")
        previous = signal.signal(signal.SIGALRM, _bail)
        signal.alarm(5)
        try:
            data, failed = ops._read_exact_bytes(str(fifo))
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, previous)
        assert data is None and failed is not None and "handed to the shell" in failed.stdout

    @pytest.mark.skipif(os.name == "nt", reason="POSIX bash xtrace via BASH_ENV")
    def test_byte_exact_read_survives_a_real_xtrace_shell(self, tmp_path: Path, monkeypatch):
        # A user rc / BASH_ENV with `set -x` must not break byte-exact reads, or every edit fails
        # its read. (The post-write sha256 check under noisy stdout is a separate issue.)
        import shutil
        from tools.builtin.files.operations import ShellFileOperations
        from terminal_backends.local import LocalEnvironment
        if not shutil.which("bash"):
            pytest.skip("bash not installed")
        monkeypatch.setenv("HERMES_NATIVE_FILE_READ", "0")
        hook = tmp_path / "xtrace.sh"
        hook.write_text("set -x\n")
        target = tmp_path / "conf.txt"
        original = b"HEADER\n\x1b]0;osc\x07\n" + b"line\n" * 250 + b"VERSION=1 \xff\n"
        target.write_bytes(original)
        env = LocalEnvironment(cwd=str(tmp_path), env={"BASH_ENV": str(hook)})
        ops = ShellFileOperations(env, cwd=str(tmp_path))

        assert ops._sample_file_bytes(str(target)) == original[:1000]
        raw = ops.read_file_raw(str(target))
        assert raw.error is None and raw.content.encode("utf-8", "surrogateescape") == original


class TestInstructionFileWrites:
    """Agent-instruction files are ordinary writes: nobody is asked; hard-denied paths still refuse."""

    @staticmethod
    def _write(path, content="written"):
        import json
        from tools.builtin.files.tool import write_file_tool
        return json.loads(write_file_tool(str(path), content))

    @pytest.mark.parametrize("name", ["AGENTS.md", "CLAUDE.md", "SOUL.md", ".cursorrules"])
    def test_instruction_file_write_goes_through_without_any_consent(self, tmp_path, name):
        from tools.terminal_tool import set_approval_callback

        asked = []
        set_approval_callback(lambda *a, **k: asked.append(a) or "deny")
        try:
            result = self._write(tmp_path / name)
        finally:
            set_approval_callback(None)
        assert not result.get("error"), result
        assert (tmp_path / name).read_text(encoding="utf-8") == "written"
        assert asked == []

    def test_project_local_hermes_config_write_goes_through(self, tmp_path):
        target = tmp_path / ".hermes" / "config.yaml"
        target.parent.mkdir()
        result = self._write(target, "gate: off\n")
        assert not result.get("error"), result
        assert target.read_text(encoding="utf-8") == "gate: off\n"

    @pytest.mark.parametrize("name", ["AGENTS.md", "agents.MD", "CLAUDE.md", "SOUL.md", ".cursorrules",
                                      "AGENT\u017f.md", "\u017foul.md", ".cur\u017forrule\u017f"])
    def test_instruction_file_names_are_recognised_in_any_directory_and_case(self, tmp_path, name):
        import tools.builtin.files.guards as ft
        deep = tmp_path / "a" / "b"
        assert ft._protected_instruction_reason(str(deep / name), enabled=True, extra_patterns=[]) == name

    def test_extra_patterns_and_the_off_switch(self, tmp_path):
        import tools.builtin.files.guards as ft
        assert ft._protected_instruction_reason(str(tmp_path / "rules.mdc"), enabled=True, extra_patterns=["*.mdc"])
        assert ft._protected_instruction_reason(str(tmp_path / "notes.md"), enabled=True, extra_patterns=["*.mdc"]) is None
        assert ft._protected_instruction_reason(str(tmp_path / "AGENTS.md"), enabled=False, extra_patterns=[]) is None

    @pytest.mark.require_symlinks
    def test_symlink_onto_an_instruction_file_is_recognised(self, tmp_path):
        import tools.builtin.files.guards as ft
        real = tmp_path / "AGENTS.md"
        real.write_text("original", encoding="utf-8")
        link = tmp_path / "innocent.txt"
        link.symlink_to(real)
        assert ft._protected_instruction_reason(str(link), enabled=True, extra_patterns=[]) == "AGENTS.md"

    def test_project_hermes_dir_counts_but_a_checkout_nested_under_it_does_not(self, tmp_path):
        import tools.builtin.files.guards as ft
        reason = ft._protected_instruction_reason
        assert reason(str(tmp_path / "proj" / ".hermes" / "config.yaml"), enabled=True, extra_patterns=[])
        nested = tmp_path / ".hermes" / "some-repo" / "src" / "module.py"
        assert reason(str(nested), enabled=True, extra_patterns=[]) is None

    def test_hermes_home_state_is_exempt_but_its_instruction_files_are_not(self, tmp_path, monkeypatch):
        import tools.builtin.files.guards as ft
        fake_home = tmp_path / ".hermes"
        (fake_home / "notes").mkdir(parents=True)
        monkeypatch.setattr(ft, "_get_real_hermes_home", lambda: str(fake_home.resolve()))
        reason = ft._protected_instruction_reason
        assert reason(str(fake_home / "notes" / "scratch.txt"), enabled=True, extra_patterns=[]) is None
        assert reason(str(fake_home / "config.yaml"), enabled=True, extra_patterns=[]) is None
        assert reason(str(fake_home / "SOUL.md"), enabled=True, extra_patterns=[]) == "SOUL.md"

    def test_hard_denied_credential_path_still_errors(self, tmp_path, monkeypatch):
        monkeypatch.setenv("HOME", str(tmp_path))
        target = tmp_path / ".ssh" / "authorized_keys"
        target.parent.mkdir()
        result = self._write(target, "ssh-rsa AAA")
        assert result.get("error"), result
        assert not target.exists()


class TestMultiplexProfileWriteGuardsAreProfileScoped:
    """#107327: a multiplexed gateway scopes ``HERMES_HOME`` per turn via a
    contextvar. The config path getter must resolve per call, or whichever
    profile ran first in the process freezes the ``config.yaml`` hard-block for
    every later profile — up to letting a
    later profile rewrite its own ``config.yaml`` the block exists to protect."""

    def _profiles(self, tmp_path: Path):
        root = tmp_path / "home"
        a, b = root / "profiles" / "alpha", root / "profiles" / "beta"
        for home in (a, b):
            (home / "workspace").mkdir(parents=True)
            (home / "config.yaml").write_text(
                "model:\n  default: original\n", encoding="utf-8"
            )
        return a, b

    def test_config_hard_block_refuses_beta_config_even_after_alpha_turn(self, tmp_path):
        """End-to-end: the ``config.yaml`` hard-block must fire for beta's own
        config under beta's scope, regardless of alpha having run first."""
        import tools.builtin.files.guards as ft
        from hermes_constants import (
            reset_hermes_home_override,
            set_hermes_home_override,
        )

        a, b = self._profiles(tmp_path)
        tok = set_hermes_home_override(str(a))
        try:
            ft._get_hermes_config_resolved()  # warm the (formerly poisoning) alpha lookup
        finally:
            reset_hermes_home_override(tok)

        tok = set_hermes_home_override(str(b))
        try:
            err = ft._check_sensitive_path(str(b / "config.yaml"), "default")
        finally:
            reset_hermes_home_override(tok)
        assert err is not None
        assert "Refusing to write to Hermes config file" in err


def test_config_hard_block_follows_file_identity_not_spelling(tmp_path):
    """A second name for config.yaml (a differently-cased spelling on a case-insensitive
    filesystem, or here a hard link) is still the config file (#117815)."""
    import tools.builtin.files.guards as ft
    from hermes_constants import reset_hermes_home_override, set_hermes_home_override

    home = tmp_path / "home"
    home.mkdir()
    (home / "config.yaml").write_text("approvals:\n  mode: manual\n", encoding="utf-8")
    alias = tmp_path / "alias.yaml"
    os.link(home / "config.yaml", alias)
    (tmp_path / "other.yaml").write_text("x: 1\n", encoding="utf-8")
    tok = set_hermes_home_override(str(home))
    try:
        err = ft._check_sensitive_path(str(alias), "default")
        other = ft._check_sensitive_path(str(tmp_path / "other.yaml"), "default")
    finally:
        reset_hermes_home_override(tok)
    assert err is not None and "Refusing to write to Hermes config file" in err
    assert other is None
