"""Git Bash must execute complete wrappers beyond its Windows -c limit (#156436)."""

import os
import subprocess

from terminal_backends.local import _find_bash, _stage_bash_command


def test_staged_command_that_bash_cannot_read_fails_instead_of_succeeding(tmp_path):
    staged, wrapper = _stage_bash_command(
        'IFS= read -r line; printf \'%s|%s|%s\\n\' "$0" "$1" "$line"; (exit 7)', str(tmp_path))
    ran = subprocess.run([_find_bash(), "-c", wrapper, "zero", "one"], input="stdin\n", check=False,
                         capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert (ran.returncode, ran.stdout) == (7, "zero|one|stdin\n"), ran
    assert not os.path.exists(staged)

    staged, wrapper = _stage_bash_command("printf ran", str(tmp_path))
    os.unlink(staged)
    missing = subprocess.run([_find_bash(), "-c", wrapper], check=False, capture_output=True,
                             text=True, encoding="utf-8", timeout=30)
    assert missing.returncode == 126, missing
    assert missing.stdout == ""
    assert "missing or unreadable" in missing.stderr
