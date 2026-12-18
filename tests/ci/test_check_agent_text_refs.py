"""scripts/ci/check_agent_text_refs.py on real temp git repos: agent text naming code that is gone."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts" / "ci"))

import check_agent_text_refs as refs


def _git(repo: Path, *args: str) -> None:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    subprocess.run(["git", *args], cwd=repo, env=env, check=True, capture_output=True, timeout=60)


def _repo(tmp_path: Path, agents_md: str) -> Path:
    repo = tmp_path / "repo"
    (repo / "tools").mkdir(parents=True)
    (repo / "apps/apple/UITests").mkdir(parents=True)
    (repo / "tools/registry.py").write_text("")
    (repo / "apps/apple/UITests/SignInTests.swift").write_text("func testSignIn() {}\n")
    (repo / "AGENTS.md").write_text(agents_md)
    _git(repo, "init", "-q")
    _git(repo, "add", ".")
    return repo


def test_existing_paths_modules_and_illustrations_pass(tmp_path):
    repo = _repo(tmp_path, "See `tools/registry.py`, `tools/registry`, `src/app`, `tools/your_tool.py`, `.venv/bin/python`.\n")
    assert refs.main(repo) == 0


def test_a_path_that_is_gone_is_named(tmp_path, capsys):
    repo = _repo(tmp_path, "Line one.\nSee `tools/deleted_tool.py:12` and `apps/desktop/AGENTS.md`.\n")
    assert refs.main(repo) == 1
    out = capsys.readouterr().out
    assert "AGENTS.md:2: `tools/deleted_tool.py` does not exist" in out
    assert "`apps/desktop/AGENTS.md`" in out


def test_a_renamed_ui_test_is_named_and_a_live_one_passes(tmp_path, capsys):
    repo = _repo(tmp_path, "Run `SignInTests/testSignIn` then `SignInTests/testGone`.\n")
    assert refs.main(repo) == 1
    out = capsys.readouterr().out
    assert "testGone" in out and "testSignIn`" not in out


def test_a_feature_file_must_keep_the_four_sections(tmp_path, capsys):
    repo = _repo(tmp_path, "ok\n")
    feature = repo / ".agents/skills/verify-x/features/login.md"
    feature.parent.mkdir(parents=True)
    feature.write_text("# Login\n\n## Sub-features\n\n## How to get to it (user POV)\n\n## Driving it with x\n\n## Gotchas\n")
    _git(repo, "add", ".")
    assert refs.main(repo) == 0
    feature.write_text("# Login\n\n## Sub-features\n\n## Gotchas\n")
    assert refs.main(repo) == 1
    assert "login.md:1" in capsys.readouterr().out
