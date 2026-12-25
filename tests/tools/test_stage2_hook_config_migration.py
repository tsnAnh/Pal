"""stage2 runs ``docker_config_migrate.py`` only when it can decide the config backend, and a backend
this build does not provide never gets the local config.yaml migrated."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
STAGE2_HOOK = REPO / "docker" / "stage2-hook.sh"


def _block() -> str:
    text = STAGE2_HOOK.read_text()
    start = text.index("# --- Migrate persisted config schema ---")
    end = text.index("\nfi\n", text.index("docker_config_migrate.py failed", start)) + len("\nfi\n")
    return text[start:end]


def _env(root: Path, backend_env: str | None) -> dict:
    env = {k: v for k, v in os.environ.items() if k != "HERMES_CONFIG_BACKEND"}
    env.update(PYTHONPATH=str(REPO), HERMES_MANAGED_DIR=str(root / "managed"))
    if backend_env is not None:
        env["HERMES_CONFIG_BACKEND"] = backend_env
    return env


def _run(home: Path, backend_env: str | None, *, stub_migration: bool = True, broken_python: bool = False) -> str:
    """The checked-in stage2 block."""
    if shutil.which("sh") is None:
        pytest.skip("sh not available")
    root = home.parent
    venv_bin = root / "install" / ".venv" / "bin"
    venv_bin.mkdir(parents=True, exist_ok=True)
    python = venv_bin / "python"  # a wrapper, not a symlink: a moved venv symlink loses its site-packages
    python.write_text("#!/bin/sh\nexit 1\n" if broken_python else f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    python.chmod(0o755)
    scripts = root / "install" / "scripts"
    scripts.mkdir(exist_ok=True)
    shutil.copy2(REPO / "scripts" / "docker_config_migrate.py", scripts)
    drop = ('drop_to_hermes() { case "$*" in *docker_config_migrate.py*) echo MIGRATE_RAN ;; *) "$@" ;; esac; }\n'
            if stub_migration else 'drop_to_hermes() { "$@"; }\n')
    script = f'set -eu\n{drop}export HERMES_HOME="{home}"\nINSTALL_DIR="{root / "install"}"\n' + _block()
    proc = subprocess.run(["sh", "-c", script], capture_output=True, text=True, timeout=60,
                          stdin=subprocess.DEVNULL, env=_env(root, backend_env), check=False)
    assert proc.returncode == 0, proc.stderr
    return proc.stdout + proc.stderr


@pytest.fixture
def home(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    (home / "config.yaml").write_text("model: {}\n")
    (tmp_path / "managed").mkdir()
    return home


def test_file_mode_migrates(home):
    out = _run(home, None)
    assert "MIGRATE_RAN" in out and "could not determine" not in out


def test_undecidable_backend_skips_migration(home):
    out = _run(home, None, broken_python=True)
    assert "MIGRATE_RAN" not in out and "could not determine the config backend" in out


@pytest.mark.parametrize("dotenv, container", [("", "remote"), ("HERMES_CONFIG_BACKEND=remote\n", None)])
def test_unprovided_backend_leaves_the_local_config_untouched(home, dotenv, container):
    (home / ".env").write_text(dotenv)
    (home / "config.yaml").write_text("_config_version: 20\nmodel: {}\n")
    before = (home / "config.yaml").read_bytes()
    out = _run(home, container, stub_migration=False)
    assert "is not a config backend" in out and "docker_config_migrate.py failed" in out, out
    assert (home / "config.yaml").read_bytes() == before
