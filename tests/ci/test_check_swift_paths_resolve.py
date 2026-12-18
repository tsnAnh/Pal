"""scripts/ci/check_swift_paths_resolve.py: a path a Swift lint is keyed on must name an existing file."""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "ci" / "check_swift_paths_resolve.py"
sys.path.insert(0, str(SCRIPT.parent))

import check_swift_paths_resolve as cpr

LINT = '''from pathlib import Path

FILES = ("App/Chat/ChatView.swift",)
ROOTS = ("App", "Packages")
SLACK_GLOBS = (("App/Profile", "Slack*.swift"),)
VIEWER = ("App", "Chat", "Media")


def scan(root: Path) -> bool:
    return (root / "App" / "Mac").is_dir()
'''


def _tree(tmp_path: Path, lint: str = LINT, allowlist: str = "App/Chat/ChatView.swift:x  reason\n",
          baseline: str = "App/Chat/ChatView.swift") -> tuple[Path, Path]:
    root, ci = tmp_path / "apps" / "apple", tmp_path / "scripts" / "ci"
    for rel in ("App/Chat/ChatView.swift", "App/Chat/Media/Player.swift", "App/Profile/SlackSetup.swift",
                "App/Mac/MacShell.swift", "Packages/PalKit/Package.swift"):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text("", encoding="utf-8")
    ci.mkdir(parents=True)
    (ci / "check_swift_demo.py").write_text(lint, encoding="utf-8")
    (ci / "demo_allowlist.txt").write_text("# header\n" + allowlist, encoding="utf-8")
    entry = {"violation": {"ruleIdentifier": "file_length", "location": {"file": baseline, "line": 1}}, "text": "}"}
    (root / ".swiftlint-baseline.json").write_text(json.dumps([entry]), encoding="utf-8")
    return root, ci


def test_paths_that_resolve_pass(tmp_path):
    assert cpr.scan(*_tree(tmp_path)) == []


def test_a_stale_baseline_key_fails(tmp_path):
    found = cpr.scan(*_tree(tmp_path, baseline="App/Chat/ChatViewOld.swift"))
    assert len(found) == 1 and found[0].startswith("apps/apple/.swiftlint-baseline.json:1: paths-resolve: `App/Chat/ChatViewOld.swift`")


def test_a_path_join_into_a_dissolved_folder_fails(tmp_path):
    root, ci = _tree(tmp_path)
    (root / "App/Mac/MacShell.swift").unlink()
    (root / "App/Mac").rmdir()
    found = cpr.scan(root, ci)
    assert len(found) == 1 and found[0].startswith("scripts/ci/check_swift_demo.py:10: paths-resolve: `App/Mac`")


def test_a_stale_allowlist_line_part_tuple_and_glob_fail(tmp_path):
    lint = LINT.replace('"Media"', '"Video"').replace('"Slack*.swift"', '"Discord*.swift"')
    found = cpr.scan(*_tree(tmp_path, lint=lint, allowlist="App/Chat/Gone.swift:x  reason\n"))
    assert sorted(entry.split(": ")[2].split("`")[1] for entry in found) == [
        "App/Chat/Gone.swift", "App/Chat/Video", "App/Profile/Discord*.swift"]


def test_the_real_tree_resolves():
    assert cpr.scan(REPO / "apps" / "apple") == []
