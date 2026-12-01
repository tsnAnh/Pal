from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest
from ruamel.yaml import YAML

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts" / "ci"))
import python_test_slices as plan


def _load_runner():
    spec = importlib.util.spec_from_file_location("rtp_coverage", REPO / "scripts" / "run_tests_parallel.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def coverage():
    runner = _load_runner()
    tests_root = REPO / "tests"
    every_file = sorted(tests_root.rglob("test_*.py"))
    discovered = runner._discover_files([tests_root])
    slices = [
        runner._slice_files(discovered, index, plan.SLICE_COUNT, {}, REPO)
        for index in plan.slice_numbers()
    ]
    return every_file, discovered, slices


def _top_dir(path: Path) -> str:
    parts = path.relative_to(REPO).parts
    return "/".join(parts[:2]) if len(parts) > 2 else parts[0]


def test_every_test_file_runs_in_exactly_one_slice_unless_its_directory_is_declared_not_run(coverage):
    every_file, _discovered, slices = coverage
    scheduled = [f for chunk in slices for f in chunk]
    assert len(scheduled) == len(set(scheduled))
    unscheduled = sorted(
        str(f.relative_to(REPO)) for f in set(every_file) - set(scheduled)
        if _top_dir(f) not in plan.NOT_RUN
    )
    assert unscheduled == [], "no CI slice runs these; move them under a suite that runs or declare the directory in NOT_RUN"


def test_a_directory_declared_not_run_still_exists_and_is_really_unscheduled(coverage):
    every_file, _discovered, slices = coverage
    scheduled = {f for chunk in slices for f in chunk}
    for directory in plan.NOT_RUN:
        files = [f for f in every_file if _top_dir(f) == directory]
        assert files, f"{directory} has no tests: drop it from NOT_RUN"
        assert not scheduled & set(files), f"{directory} runs in CI: drop it from NOT_RUN"


def test_every_not_run_directory_states_why():
    assert all(reason.strip() for reason in plan.NOT_RUN.values())


def test_slices_are_balanced_by_the_committed_weights(coverage):
    _every_file, _discovered, slices = coverage
    weights = json.loads((REPO / "tests" / "ci" / "slice_weights.json").read_text(encoding="utf-8"))

    def estimate(chunk):
        return sum(weights.get(str(f.relative_to(REPO)), 2.0) for f in chunk)

    totals = [estimate(chunk) for chunk in slices]
    assert max(totals) <= 1.15 * (sum(totals) / len(totals))


def test_the_tests_job_runs_every_slice_of_all_of_tests_against_the_known_failures():
    workflow = YAML(typ="base").load((REPO / ".github" / "workflows" / "python.yml").read_text(encoding="utf-8"))
    job = workflow["jobs"]["tests"]
    assert job["strategy"]["matrix"]["slice"] == "${{ fromJSON(needs.changes.outputs.python_test_slices) }}"
    command = " ".join(job["steps"][-1]["run"].split())
    assert command == (
        "scripts/run_tests.sh tests"
        " --slice ${{ matrix.slice }}/${{ needs.changes.outputs.python_test_slice_count }}"
        f" --known-failures {plan.KNOWN_FAILURES}"
    )
    assert "ci" in workflow["jobs"] and "tests" in workflow["jobs"]["ci"]["needs"]


def test_every_known_failure_names_an_existing_test_file_and_its_root_cause():
    known = json.loads((REPO / plan.KNOWN_FAILURES).read_text(encoding="utf-8"))
    missing = [test_id for test_id in known if not (REPO / test_id.split("::", 1)[0]).is_file()]
    assert missing == []
    assert all(isinstance(reason, str) and reason.strip() for reason in known.values())
    assert [test_id for test_id in known if test_id.split("::", 1)[0].startswith(tuple(plan.NOT_RUN))] == []
