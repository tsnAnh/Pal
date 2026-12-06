"""The cron home-arg guard: in-flight liveness/release calls carry home=, no Path(key[0])."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "ci" / "check_cron_home_arg.py"

sys.path.insert(0, str(SCRIPT.parent))

from check_cron_home_arg import find_violations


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
    repo_root = SCRIPT.parents[2]
    result = _run(repo_root)

    assert result.returncode == 0, result.stdout + result.stderr


def test_seeded_violation_fails_and_the_fix_passes(tmp_path):
    bad = (
        "from pathlib import Path\n"
        "def f(job_id, key):\n"
        "    is_job_running(job_id)\n"
        "    scheduler.release_running_job(job_id, owner=o)\n"
        "    return Path(key[0])\n"
    )
    good = (
        "def f(job_id, key):\n"
        "    is_job_running(job_id, home=h)\n"
        "    scheduler.release_running_job(job_id, home=h, owner=o)\n"
        "    return _inflight_home_path(key[0])\n"
    )
    repo = _git_repo(tmp_path, {"cron/worker.py": bad})

    failing = _run(repo)

    assert failing.returncode == 1
    assert "cron/worker.py:3:" in failing.stdout
    assert "cron/worker.py:4:" in failing.stdout
    assert "cron/worker.py:5:" in failing.stdout

    (repo / "cron/worker.py").write_text(good, encoding="utf-8")

    assert _run(repo).returncode == 0


def test_tests_and_unrelated_calls_are_ignored(tmp_path):
    repo = _git_repo(
        tmp_path,
        {
            "tests/cron/test_x.py": "is_job_running('a')\n",
            "cron/other.py": "Path(parts[0])\nPath(other[1])\ndef is_job_running(job_id): ...\n",
        },
    )

    assert _run(repo).returncode == 0


@pytest.mark.parametrize(
    "source",
    ["is_job_running(a, home=h)", "x.release_running_job(a, **kw, home=h)"],
)
def test_home_keyword_satisfies_the_rule(source):
    assert find_violations(source) == []
