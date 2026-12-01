from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "ci"))
import swift_test


def _summary(passed: int, failed: int, failures: list[dict] | None = None) -> dict:
    return {"passedTests": passed, "failedTests": failed, "skippedTests": 2, "testFailures": failures or []}


def test_a_bundle_with_a_failing_test_fails_and_names_it():
    outcome = swift_test.parse_summary(
        "palkit",
        _summary(10, 1, [{"testIdentifierString": "Suite/case()", "failureText": "Expectation failed: a == b"}]),
    )
    assert not outcome.ok
    assert [f.test_id for f in outcome.new_failures] == ["Suite/case()"]
    assert "Suite/case(): Expectation failed: a == b" in swift_test.render([outcome])


def test_a_bundle_where_no_test_ran_fails():
    assert not swift_test.parse_summary("macos", _summary(0, 0)).ok


def test_a_clean_bundle_passes_even_with_skips():
    assert swift_test.parse_summary("paldesign", _summary(298, 0)).ok


def test_the_newest_runtime_wins_and_a_booted_phone_is_preferred():
    devices = {
        "com.apple.CoreSimulator.SimRuntime.iOS-26-4": [
            {"udid": "old", "name": "iPhone 16", "isAvailable": True, "state": "Shutdown"},
        ],
        "com.apple.CoreSimulator.SimRuntime.iOS-27-1": [
            {"udid": "pad", "name": "iPad Pro", "isAvailable": True, "state": "Booted"},
            {"udid": "phone-a", "name": "iPhone 17", "isAvailable": True, "state": "Shutdown"},
            {"udid": "phone-b", "name": "iPhone 17 Pro", "isAvailable": True, "state": "Booted"},
            {"udid": "gone", "name": "iPhone 18", "isAvailable": False, "state": "Booted"},
        ],
        "com.apple.CoreSimulator.SimRuntime.watchOS-12-0": [
            {"udid": "watch", "name": "iPhone Mirror", "isAvailable": True, "state": "Shutdown"},
        ],
    }
    assert swift_test.pick_simulator(devices) == "phone-b"


def test_no_phone_is_an_error():
    with pytest.raises(SystemExit):
        swift_test.pick_simulator({"com.apple.CoreSimulator.SimRuntime.iOS-27-1": []})


def test_a_baselined_failure_is_reported_but_does_not_fail_and_a_new_one_does():
    red = {"testIdentifierString": "Old/red()", "failureText": "x"}
    fresh = {"testIdentifierString": "New/red()", "failureText": "y"}
    known = {"Old/red()": "tracked", "Gone/green()": "tracked"}
    only_known = swift_test.parse_summary("macos", _summary(5, 1, [red]), known)
    assert only_known.ok
    assert only_known.fixed_known == ("Gone/green()",)
    rendered = swift_test.render([only_known])
    assert "Known red in macos" in rendered and "Gone/green()" in rendered
    assert not swift_test.parse_summary("macos", _summary(5, 2, [red, fresh]), known).ok


def test_a_failure_without_a_named_test_fails_even_when_every_named_one_is_baselined():
    red = {"testIdentifierString": "Old/red()", "failureText": "x"}
    assert not swift_test.parse_summary("macos", _summary(5, 2, [red]), {"Old/red()": "tracked"}).ok


def test_a_swift_test_log_yields_failed_and_passed_tests_without_a_run_summary():
    log = "\n".join([
        "\u2718  Test forceWritesAnEqualValue() recorded an issue at RosterApplyGuardTests.swift:75:9: Expectation failed: hits == 1",
        "\u2718  Test forceWritesAnEqualValue() failed after 0.5 seconds with 1 issue.",
        "\u2714  Test other() passed after 0.1 seconds.",
        "\u2714  Test case passing 1 argument x to param(x:) passed after 0.1 seconds.",
        "\u2718  Test param(x:) with 3 test cases failed after 0.2 seconds with 1 issue.",
        "\u2714  Test fine(x:) with 2 test cases passed after 0.2 seconds.",
        "\u2714  Suite \"S\" passed after 1 seconds.",
    ])
    outcome = swift_test.parse_swift_testing_log("palkit", log, {"forceWritesAnEqualValue()": "tracked"})
    assert (outcome.passed, outcome.failed) == (2, 2)
    assert [f.test_id for f in outcome.new_failures] == ["param(x:)"]
    assert outcome.known_failures[0].text.startswith("RosterApplyGuardTests.swift:75:9")
    assert not outcome.ok
    assert swift_test.parse_swift_testing_log("palkit", "\u2714  Test a() passed after 1 seconds.").ok


def test_a_nonzero_swift_test_exit_without_a_named_failure_fails():
    log = "\u2714  Test a() passed after 1 seconds."
    assert not swift_test.parse_swift_testing_log("palkit", log, exit_code=1).ok
    red = "\u2718  Test a() failed after 1 seconds with 1 issue."
    assert swift_test.parse_swift_testing_log("palkit", red, {"a()": "tracked"}, exit_code=1).ok
