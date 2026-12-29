"""Windows-path viability of the bot relay waiter (#93590).

``waiter_command`` used to embed the reply path into generated ``python -c`` source, where the
Windows execution layer's backslash folding turned ``C:\\Users`` into a unicode escape and
SyntaxErrored the script. The waiter now takes the path as argv, rewritten to forward slashes:
the tracked local backend runs commands through Git Bash there.
"""


import pytest

from bots import relay as bot_relay


@pytest.mark.platforms("linux")
def test_local_delivery_resolves_sibling_hermes(tmp_path, monkeypatch):
    bin_dir = tmp_path / "venv" / "bin"
    bin_dir.mkdir(parents=True)
    sibling = bin_dir / "hermes"
    sibling.touch()
    sibling.chmod(0o755)
    monkeypatch.setattr("sys.executable", str(bin_dir / "python"))
    # The checkout's own published launcher (.hermes/bin, written by scripts/run_tests.sh's venv
    # step) outranks the sibling by design (#124868): keep it out of this probe.
    monkeypatch.setattr("hermes_cli._startup_fast.project_root_str", lambda: str(tmp_path / "checkout"))

    assert bot_relay._hermes_cli() == str(sibling)


def test_local_delivery_uses_shutil_which_when_no_sibling(tmp_path, monkeypatch):
    """Without a venv sibling, a PATH hit (shutil.which) wins next —
    interactive shells keep resolving exactly what they resolve today."""
    empty = tmp_path / "nowhere"
    empty.mkdir(parents=True)
    monkeypatch.setattr("sys.executable", str(empty / "python"))
    # Keep this checkout's own published install launcher out of the resolution
    # when probing the fallback ladder (#124868).
    monkeypatch.setattr("hermes_cli._startup_fast.project_root_str", lambda: str(empty))
    which_hit = str(tmp_path / "usr-local-bin" / "hermes")
    monkeypatch.setattr(
        bot_relay.shutil, "which", lambda name: which_hit if name == "hermes" else None
    )

    assert bot_relay._hermes_cli() == which_hit


def test_local_delivery_falls_back_to_bare_name(tmp_path, monkeypatch):
    empty = tmp_path / "nowhere"
    empty.mkdir(parents=True)
    monkeypatch.setattr("sys.executable", str(empty / "python"))
    monkeypatch.setattr(bot_relay.shutil, "which", lambda name: None)
    monkeypatch.setattr("hermes_cli._startup_fast.project_root_str", lambda: str(empty))

    assert bot_relay._hermes_cli() == "hermes"
