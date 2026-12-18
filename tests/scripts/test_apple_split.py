"""apps/apple/Scripts/split/split.py on a temp git repo: moves, path rewrites, reruns and refusals."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "apps" / "apple" / "Scripts" / "split" / "split.py"
sys.path.insert(0, str(SCRIPT.parent))

import split

OLD = "apps/apple/App/Platform/ChatPlatform.swift"
NEW = "apps/apple/App/Chat/ChatPlatform.swift"
MAP = "Platform/ChatPlatform.swift -> Chat/ChatPlatform.swift\n"
LINT = '''PLATFORM = "App/Platform/ChatPlatform.swift"
PANE_DIRS = ("App/Platform",)
'''
BASELINE = [{"violation": {"ruleIdentifier": "file_length", "location": {"file": "App/Platform/ChatPlatform.swift", "line": 1}},
             "text": 'let path = "App/Platform/ChatPlatform.swift"'}]


def _git(repo: Path, *args: str) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    proc = subprocess.run(["git", *args], cwd=repo, env=env, capture_output=True, text=True, timeout=60, check=False)
    assert proc.returncode == 0, (args, proc.stderr)
    return proc.stdout


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for key in [k for k in os.environ if k.startswith("GIT_")]:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    files = {
        OLD: "struct ChatPlatform {}\n",
        "apps/apple/App/Chat/ChatView.swift": "struct ChatView {}\n",
        "scripts/ci/check_swift_demo.py": LINT,
        "scripts/ci/demo_allowlist.txt": "App/Platform/ChatPlatform.swift:ChatMacHeaderHost  reason\n",
        "apps/apple/.swiftlint-baseline.json": json.dumps(BASELINE, separators=(",", ":")),
        "apps/apple/AGENTS.md": "The Mac header lives in `apps/apple/App/Platform/ChatPlatform.swift`.\n",
        "website/docs/pal.md": "See App/Platform/ChatPlatform.swiftlint and App/Platform/ChatPlatform.swift.\n",
        "moves.txt": MAP,
    }
    for rel, body in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(body, encoding="utf-8")
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "-c", "user.email=t@example.invalid", "-c", "user.name=t", "add", "-A")
    _git(tmp_path, "-c", "user.email=t@example.invalid", "-c", "user.name=t", "commit", "-qm", "base")
    return tmp_path


def _apply(repo: Path) -> int:
    return split.main(["--repo", str(repo), "apply", str(repo / "moves.txt")])


def _snapshot(repo: Path) -> dict[str, str]:
    return {rel: (repo / rel).read_text(encoding="utf-8") for rel in _git(repo, "ls-files").split() + [NEW] if (repo / rel).is_file()}


def test_apply_moves_with_git_rewrites_exact_paths_and_lists_a_folder_constant(repo, capsys):
    assert _apply(repo) == 1
    out = capsys.readouterr().out
    assert not (repo / OLD).exists() and (repo / NEW).is_file()
    assert f"R  {OLD} -> {NEW}" in _git(repo, "status", "--short")
    lint = (repo / "scripts/ci/check_swift_demo.py").read_text(encoding="utf-8")
    assert 'PLATFORM = "App/Chat/ChatPlatform.swift"' in lint and 'PANE_DIRS = ("App/Platform",)' in lint
    assert "scripts/ci/check_swift_demo.py:2: `App/Platform` covers App/Platform/ChatPlatform.swift" in out
    assert (repo / "scripts/ci/demo_allowlist.txt").read_text(encoding="utf-8").startswith("App/Chat/ChatPlatform.swift:")
    baseline = json.loads((repo / "apps/apple/.swiftlint-baseline.json").read_text(encoding="utf-8"))
    assert baseline[0]["violation"]["location"]["file"] == "App/Chat/ChatPlatform.swift"
    assert baseline[0]["text"] == BASELINE[0]["text"]
    assert "`apps/apple/App/Chat/ChatPlatform.swift`" in (repo / "apps/apple/AGENTS.md").read_text(encoding="utf-8")
    assert (repo / "website/docs/pal.md").read_text(encoding="utf-8") == (
        "See App/Platform/ChatPlatform.swiftlint and App/Chat/ChatPlatform.swift.\n")


def test_rerun_changes_nothing_and_passes_once_the_constant_follows_the_file(repo, capsys):
    _apply(repo)
    after_first = _snapshot(repo)
    assert _apply(repo) == 1
    assert _snapshot(repo) == after_first
    lint = repo / "scripts/ci/check_swift_demo.py"
    lint.write_text(lint.read_text(encoding="utf-8").replace('("App/Platform",)', '("App/Platform", "App/Chat")'), encoding="utf-8")
    capsys.readouterr()
    assert _apply(repo) == 0, capsys.readouterr().out


def test_a_move_whose_both_paths_exist_moves_nothing(repo):
    (repo / NEW).write_text("struct Other {}\n", encoding="utf-8")
    assert _apply(repo) == 1
    assert (repo / OLD).is_file() and "ChatPlatform.swift" not in _git(repo, "status", "--short").replace("?? " + NEW, "")
    assert 'PLATFORM = "App/Platform/ChatPlatform.swift"' in (repo / "scripts/ci/check_swift_demo.py").read_text(encoding="utf-8")


def test_check_fails_until_a_committed_map_is_applied(repo, capsys):
    moves = repo / split.MOVES
    moves.mkdir(parents=True)
    (moves / "02-chat.txt").write_text(MAP, encoding="utf-8")
    assert split.main(["--repo", str(repo), "check"]) == 1
    assert "App/Platform/ChatPlatform.swift is still at its old path" in capsys.readouterr().out
    _apply(repo)
    assert split.main(["--repo", str(repo), "check"]) == 0


def test_a_malformed_map_is_rejected_before_anything_moves(repo, capsys):
    (repo / "moves.txt").write_text("Platform/ -> Chat/ChatPlatform.swift\n", encoding="utf-8")
    assert _apply(repo) == 2
    assert "line 1" in capsys.readouterr().err and (repo / OLD).is_file()
