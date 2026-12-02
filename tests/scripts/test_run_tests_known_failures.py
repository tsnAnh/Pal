from __future__ import annotations

import json

import pytest

from scripts.run_tests_known_failures import FileFailure, failing_ids, judge, load_known_failures, render

SUMMARY = """\
=========================== short test summary info ============================
FAILED tests/a/test_x.py::test_one - AssertionError: assert 1 == 2
FAILED tests/a/test_x.py::TestK::test_two[case a-1] - assert False
ERROR tests/a/test_x.py::test_setup - RuntimeError: boom
ERROR agent.chat:run.py:12 something logged at error level
"""


def test_the_ids_are_read_from_the_short_summary_and_not_from_logged_errors():
    assert failing_ids(SUMMARY) == (
        "tests/a/test_x.py::test_one",
        "tests/a/test_x.py::TestK::test_two[case a-1]",
        "tests/a/test_x.py::test_setup",
    )


def test_a_collection_error_names_its_file():
    assert failing_ids("ERROR tests/a/test_y.py - ImportError: no module named z\n") == ("tests/a/test_y.py",)


def test_a_failure_that_is_listed_does_not_fail_the_run():
    known = {"tests/a/test_x.py::test_one": "cause"}
    verdict = judge(known, [FileFailure("tests/a/test_x.py", "FAILED tests/a/test_x.py::test_one - boom\n")],
                    ["tests/a/test_x.py"])
    assert verdict.ok and verdict.known == ("tests/a/test_x.py::test_one",)


def test_a_failure_that_is_not_listed_fails_the_run_and_is_named():
    verdict = judge({}, [FileFailure("tests/a/test_x.py", "FAILED tests/a/test_x.py::test_new - boom\n")],
                    ["tests/a/test_x.py"])
    assert not verdict.ok
    assert verdict.new == ("tests/a/test_x.py::test_new",)
    assert "tests/a/test_x.py::test_new" in render(verdict, {})


def test_a_listed_test_that_passes_must_leave_the_list():
    known = {"tests/a/test_x.py::test_one": "cause"}
    verdict = judge(known, [], ["tests/a/test_x.py"])
    assert not verdict.ok
    assert verdict.fixed == ("tests/a/test_x.py::test_one",)
    assert "delete these entries" in render(verdict, known)


def test_a_listed_test_in_a_file_outside_this_slice_is_left_alone():
    known = {"tests/b/test_z.py::test_one": "cause"}
    assert judge(known, [], ["tests/a/test_x.py"]).ok


def test_a_file_that_fails_without_naming_a_test_fails_the_run():
    verdict = judge({}, [FileFailure("tests/a/test_x.py", "Fatal Python error: Segmentation fault\n")],
                    ["tests/a/test_x.py"])
    assert not verdict.ok
    assert verdict.unattributed == ("tests/a/test_x.py",)


def test_the_list_must_give_every_entry_a_root_cause(tmp_path):
    path = tmp_path / "known.json"
    path.write_text(json.dumps({"tests/a/test_x.py::test_one": "  "}))
    with pytest.raises(ValueError):
        load_known_failures(path)
    path.write_text(json.dumps({"tests/a/test_x.py::test_one": "the fixture needs a model gateway"}))
    assert load_known_failures(path) == {"tests/a/test_x.py::test_one": "the fixture needs a model gateway"}
