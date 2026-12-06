"""The host-keyed skip ratchet: skipif/skip on sys.platform, os.name, platform.system() only go down."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "ci" / "check_test_platform_skips.py"

sys.path.insert(0, str(SCRIPT.parent))

from check_test_platform_skips import find_violations


def _run(repo: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), str(repo)], capture_output=True, text=True, check=False)


def _git_repo(root: Path, files: dict[str, str]) -> Path:
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    for rel, body in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    return root


def test_current_tree_is_clean():
    result = _run(SCRIPT.parents[2])

    assert result.returncode == 0, result.stdout + result.stderr


def test_seeded_violation_fails_and_the_fix_passes(tmp_path):
    bad = (
        "import sys, pytest\n"
        "@pytest.mark.skipif(sys.platform == 'win32', reason='posix')\n"
        "def test_a(): ...\n"
    )
    good = (
        "import pytest\n"
        "@pytest.mark.platforms('posix')\n"
        "def test_a(): ...\n"
    )
    repo = _git_repo(tmp_path, {"tests/test_a.py": bad})

    failing = _run(repo)

    assert failing.returncode == 1
    assert "tests/test_a.py:2:" in failing.stdout

    (repo / "tests/test_a.py").write_text(good, encoding="utf-8")

    assert _run(repo).returncode == 0


def test_baseline_allows_existing_and_rejects_growth_and_stale_counts(tmp_path):
    one = "import sys, pytest\npytestmark = pytest.mark.skipif(sys.platform == 'win32')\n"
    two = one + "def test_b():\n    if sys.platform == 'darwin':\n        pytest.skip('mac')\n"
    repo = _git_repo(tmp_path, {"tests/test_a.py": one})
    baseline = repo / "scripts/ci/test_platform_skips_baseline.json"
    baseline.parent.mkdir(parents=True)
    baseline.write_text(json.dumps({"tests/test_a.py": 1}), encoding="utf-8")

    assert _run(repo).returncode == 0

    (repo / "tests/test_a.py").write_text(two, encoding="utf-8")
    assert _run(repo).returncode == 1

    baseline.write_text(json.dumps({"tests/test_a.py": 3}), encoding="utf-8")
    assert _run(repo).returncode == 1


def test_non_host_skips_are_not_flagged():
    source = (
        "import os, pytest\n"
        "@pytest.mark.skipif(os.geteuid() == 0, reason='root')\n"
        "def test_a(): ...\n"
        "def test_b():\n    pytest.skip('no sys.platform here')\n"
        "x = os.name\n"
    )

    assert find_violations(source) == []
