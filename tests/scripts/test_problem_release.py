"""scripts/problem_release: a merged report fix is released once, retried once, and named when it fails."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from scripts.problem_release import Fix, Held, Proof, StepFailed, judge, prove, twice
from scripts.problem_release import __main__ as cli
from scripts.problem_release import mac, testflight
from scripts.problem_replay.case import Case, Layer
from scripts.problem_replay.run import Outcome, Result

CASE = "tests/replay/cases/card-vanishes.json"
APP = "apps/apple/App/Chat.swift"
MERGED = {"merged": True, "base": {"ref": "main"}, "body": "Fixes a bug.\n\nProblem-report: 12\nProblem-report: #7\n"}


def test_a_merged_fix_names_its_reports_and_ships_an_app_change_with_its_replay_case():
    assert judge(MERGED, [APP, CASE, "README.md"]) == Fix((7, 12), (CASE,))


@pytest.mark.parametrize("body", [
    "Problem-report: 12\r\nProblem-report: #7\r\n",
    "Fixes a bug.\r\n\r\nProblem-report: 12\r\nProblem-report: 7",
    "Problem-report: 12 \r\n\r\nProblem-report:\t7\t\r\n",
], ids=["crlf", "crlf-last-line-bare", "crlf-with-spaces"])
def test_a_body_edited_on_github_with_windows_line_endings_still_names_its_reports(body):
    assert judge({**MERGED, "body": body}, [APP, CASE]) == Fix((7, 12), (CASE,))


@pytest.mark.parametrize("pull", [
    {**MERGED, "merged": False},
    {**MERGED, "base": {"ref": "dev"}},
    {**MERGED, "body": "Fixes a bug that no sender reported."},
    {**MERGED, "body": "see Problem-report: 12 and more"},
    {**MERGED, "body": None},
], ids=["unmerged", "other-base", "no-report", "report-inside-prose", "no-body"])
def test_a_merge_that_names_no_report_stays_quiet(pull):
    assert judge(pull, [APP, CASE]) is None


@pytest.mark.parametrize("changed, why", [
    ([APP], "no replay case"),
    ([CASE], "nothing under apps/apple"),
    (["tests/replay/cases/notes.md", APP], "no replay case"),
    ([], "no replay case"),
], ids=["no-case", "no-app", "case-not-json", "nothing"])
def test_a_merge_that_names_a_report_but_cannot_release_it_is_held_with_the_reason(changed, why):
    held = judge(MERGED, changed)
    assert isinstance(held, Held) and held.reports == (7, 12) and why.split()[1] in held.why


def write_case(root: Path) -> None:
    (root / CASE).parent.mkdir(parents=True, exist_ok=True)
    (root / CASE).write_text(json.dumps({"replay": 1, "id": "card-vanishes", "layer": "timeline", "signature": {}}))


def outcomes(before: Outcome, after: Outcome):
    seen = []

    def run(case: Case, tree: Path) -> Result:
        seen.append((case.id, tree.name))
        return Result(before if tree.name == "before" else after, "")

    return run, seen


def trees(tmp_path):
    before, after = tmp_path / "before", tmp_path / "after"
    write_case(after)
    return before, after


@pytest.mark.parametrize("before, after, ok", [
    (Outcome.RED, Outcome.GREEN, True),
    (Outcome.GREEN, Outcome.GREEN, False),
    (Outcome.RED, Outcome.RED, False),
    (Outcome.ERROR, Outcome.GREEN, False),
    (Outcome.RED, Outcome.ERROR, False),
])
def test_only_a_replay_red_before_the_fix_and_green_with_it_qualifies(tmp_path, before, after, ok):
    run, seen = outcomes(before, after)
    proof = prove([CASE], *trees(tmp_path), run=run)
    assert proof.ok is ok
    assert seen[0] == ("card-vanishes", "before")


def test_a_tap_replay_is_held_not_silently_errored(tmp_path):
    before, after = trees(tmp_path)
    (after / CASE).write_text(json.dumps({"replay": 1, "id": "tap-case", "layer": "tap", "signature": {}}))
    proof = prove([CASE], before, after, run=lambda *a: pytest.fail("a tap case is not run here"))
    assert proof.ok is False and "tap replay" in proof.why and "by hand" in proof.why


def test_a_fix_with_no_case_is_no_proof(tmp_path):
    assert prove([], *trees(tmp_path)).ok is False


def attempts(*results):
    calls = []

    def attempt():
        calls.append(1)
        outcome = results[len(calls) - 1]
        if isinstance(outcome, StepFailed):
            raise outcome
        return outcome

    return attempt, calls


def test_a_step_that_fails_is_retried_once():
    attempt, calls = attempts(StepFailed("upload"), "build-7")
    assert twice(attempt) == "build-7" and len(calls) == 2


def test_the_second_failure_names_its_step_and_nothing_runs_a_third_time():
    attempt, calls = attempts(StepFailed("build"), StepFailed("processing"), "never")
    with pytest.raises(StepFailed) as failure:
        twice(attempt)
    assert failure.value.step == "processing" and len(calls) == 2


def test_a_success_is_not_retried():
    attempt, calls = attempts("5")
    assert twice(attempt) == "5" and len(calls) == 1


@pytest.mark.parametrize("build, beta, want", [
    (None, None, testflight.Verdict.PENDING),
    ({"processingState": "PROCESSING"}, None, testflight.Verdict.PENDING),
    ({"processingState": "VALID"}, None, testflight.Verdict.PENDING),
    ({"processingState": "VALID"}, {"internalBuildState": "PROCESSING"}, testflight.Verdict.PENDING),
    ({"processingState": "VALID"}, {"internalBuildState": "READY_FOR_BETA_TESTING"}, testflight.Verdict.READY),
    ({"processingState": "VALID"}, {"internalBuildState": "IN_BETA_TESTING"}, testflight.Verdict.READY),
    ({"processingState": "VALID"}, {"internalBuildState": "MISSING_EXPORT_COMPLIANCE"}, testflight.Verdict.BLOCKED),
    ({"processingState": "VALID"}, {"internalBuildState": "EXPIRED"}, testflight.Verdict.BLOCKED),
    ({"processingState": "INVALID"}, None, testflight.Verdict.BLOCKED),
    ({"processingState": "FAILED"}, {"internalBuildState": "IN_BETA_TESTING"}, testflight.Verdict.BLOCKED),
])
def test_a_build_is_installable_only_when_processed_and_ready_for_testers(build, beta, want):
    assert testflight.verdict(build, beta) is want


class Clock:
    now = 0.0

    def sleep(self, seconds):
        self.now += seconds

    def __call__(self):
        return self.now


def test_the_wait_ends_when_the_build_becomes_installable():
    clock, answers = Clock(), iter([testflight.Verdict.PENDING] * 3 + [testflight.Verdict.READY])
    testflight.wait_installable(lambda: next(answers), sleep=clock.sleep, clock=clock)
    assert clock.now == 3 * testflight.POLL_SECONDS


@pytest.mark.parametrize("verdict", [testflight.Verdict.BLOCKED, testflight.Verdict.PENDING])
def test_a_blocked_or_never_ready_build_fails_the_processing_step(verdict):
    clock = Clock()
    with pytest.raises(StepFailed) as failure:
        testflight.wait_installable(lambda: verdict, sleep=clock.sleep, clock=clock, timeout=300)
    assert failure.value.step == "processing"


def fake_script(tmp_path, code):
    script = tmp_path / "testflight"
    script.write_text(f"#!/bin/sh\nexit {code}\n")
    script.chmod(0o755)
    return script


@pytest.mark.parametrize("code, step", [(3, "build"), (4, "upload"), (1, "build")])
def test_the_upload_script_names_the_step_that_failed(tmp_path, code, step):
    with pytest.raises(StepFailed) as failure:
        testflight.upload("261225.1200", None, fake_script(tmp_path, code))
    assert failure.value.step == step


def test_a_clean_upload_raises_nothing(tmp_path):
    testflight.upload("261225.1200", None, fake_script(tmp_path, 0))


def test_the_token_signature_is_the_raw_64_bytes_of_the_der_pair():
    r, s = b"\x01" * 32, b"\x00\x80" + b"\x02" * 31
    der = b"\x30\x45\x02\x20" + r + b"\x02\x21" + s
    assert testflight._raw_signature(der) == r + b"\x80" + b"\x02" * 31


def test_a_token_is_signed_with_the_key_file_and_carries_no_key_material(tmp_path):
    key = tmp_path / "key.p8"
    subprocess.run(["openssl", "genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256", "-out", str(key)],
                   check=True, capture_output=True)
    head, claims, signature = testflight.token(testflight.Credentials(key, "KEYID1", "issuer-1"), now=1000).split(".")
    import base64

    def pad(text):
        return text + "=" * (-len(text) % 4)

    assert json.loads(base64.urlsafe_b64decode(pad(head))) == {"alg": "ES256", "kid": "KEYID1", "typ": "JWT"}
    assert json.loads(base64.urlsafe_b64decode(pad(claims)))["exp"] == 1600
    assert len(base64.urlsafe_b64decode(pad(signature))) == 64


class FakeGh:
    def __init__(self, runs, outcomes, releases="pal-mac-261225.1200\n"):
        self.runs, self.outcomes, self.releases, self.reruns = runs, list(outcomes), releases, 0

    def __call__(self, *args):
        if args[:2] == ("run", "list"):
            return json.dumps(self.runs)
        if args[:2] == ("run", "watch"):
            self.runs[0]["status"], self.runs[0]["conclusion"] = "completed", self.outcomes.pop(0)
            return ""
        if args[:2] == ("run", "rerun"):
            self.reruns += 1
            return ""
        if args[:2] == ("run", "view"):
            return json.dumps({"jobs": [{"steps": [{"name": "Install xcodegen", "conclusion": "success"},
                                                   {"name": "Build, notarize and publish", "conclusion": "failure"}]}]})
        if args[0] == "api":
            return self.releases
        raise AssertionError(args)


def run_entry(id, sha, status="completed", conclusion="success"):
    return {"databaseId": id, "headSha": sha, "status": status, "conclusion": conclusion}


def test_the_mac_release_that_holds_the_fix_is_the_oldest_run_that_was_not_replaced():
    listed = [mac.Run(4, "d", "completed", "success"), mac.Run(3, "c", "completed", "cancelled"),
              mac.Run(2, "b", "completed", "success"), mac.Run(1, "a", "completed", "success")]
    def holds(fix, sha):
        return sha in {"b", "c", "d"}

    assert mac.containing("b", listed, holds).id == 2
    assert mac.containing("c", [listed[1], listed[0]], holds).id == 4
    assert mac.containing("z", listed, lambda fix, sha: False) is None


def test_the_mac_build_is_the_one_released_from_the_run_that_holds_the_fix():
    gh = FakeGh([run_entry(8, "b", "in_progress", None)], ["success"])
    assert mac.released("b", gh, lambda fix, sha: True, lambda _: None) == "261225.1200" and gh.reruns == 0


def test_a_failed_mac_run_is_rerun_once_and_then_succeeds():
    gh = FakeGh([run_entry(8, "b", "in_progress", None)], ["failure", "success"])
    assert mac.released("b", gh, lambda fix, sha: True, lambda _: None) == "261225.1200" and gh.reruns == 1


def test_a_mac_run_that_fails_twice_names_its_failing_step():
    gh = FakeGh([run_entry(8, "b", "in_progress", None)], ["failure", "failure", "success"])
    with pytest.raises(StepFailed) as failure:
        mac.released("b", gh, lambda fix, sha: True, lambda _: None)
    assert failure.value.step == "mac Build, notarize and publish" and gh.reruns == 1


def test_a_mac_release_that_never_starts_fails_instead_of_waiting_forever():
    sleeps = []
    with pytest.raises(StepFailed):
        mac.released("b", FakeGh([], []), lambda fix, sha: True, sleeps.append)
    assert len(sleeps) == mac.APPEAR_ATTEMPTS


def parts(tmp_path, mac_part, ios_part):
    for name, part in (("mac", mac_part), ("ios", ios_part)):
        if part is not None:
            (tmp_path / f"part-{name}.json").write_text(json.dumps({"platform": name, **part}))
    return ["result", "--fix", "f" * 40, "--reports", "12,7", "--mac", str(tmp_path / "part-mac.json"),
            "--ios", str(tmp_path / "part-ios.json"), "--out", str(tmp_path), "--ships", "true", "--gate-result",
            "success", "--gate-qualified", "true"]


def test_both_builds_make_a_result_without_a_failure(tmp_path, capsys):
    argv = parts(tmp_path, {"build": "1.1", "failed": None}, {"build": "1.2", "failed": None})
    assert cli.main(argv) == 0
    assert json.loads((tmp_path / "release-result.json").read_text()) == {
        "fix": "f" * 40, "reports": [12, 7], "builds": {"mac": "1.1", "ios": "1.2"}, "failed": None,
        "held": None}


@pytest.mark.parametrize("mac_part, ios_part, failed", [
    ({"build": "1.1", "failed": None}, {"build": None, "failed": "processing"}, "processing"),
    ({"build": None, "failed": "mac run"}, {"build": "1.2", "failed": None}, "mac run"),
    ({"build": "1.1", "failed": None}, None, "ios release did not finish"),
])
def test_a_platform_that_failed_or_never_reported_fails_the_result_by_report_number(tmp_path, capsys, mac_part,
                                                                                    ios_part, failed):
    assert cli.main(parts(tmp_path, mac_part, ios_part)) == 1
    out = capsys.readouterr().out
    assert f"::error::report 12: {failed} failed after one retry" in out and "::error::report 7:" in out
    assert json.loads((tmp_path / "release-result.json").read_text())["failed"] == failed


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def merged_repo(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "t@example.test")
    git(repo, "config", "user.name", "t")
    (repo / "README.md").write_text("start")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "start")
    for path in (APP, CASE):
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text("fix")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "fix")
    monkeypatch.setattr(cli, "REPO", repo)
    out = tmp_path / "github-output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))

    def event(**pull):
        path = tmp_path / "event.json"
        path.write_text(json.dumps({"pull_request": {**MERGED, "merge_commit_sha": git(repo, "rev-parse", "HEAD"),
                                                     **pull}}))
        return path

    return repo, event, out


def test_the_merge_event_of_a_report_fix_starts_the_release(merged_repo):
    repo, event, out = merged_repo
    assert cli.main(["trigger", "--event", str(event())]) == 0
    sha = git(repo, "rev-parse", "HEAD")
    assert out.read_text().splitlines() == ["reports=7,12", f"fix={sha}", "ships=true", "why="]


def test_a_merge_that_names_no_report_starts_nothing_and_is_quiet(merged_repo):
    _, event, out = merged_repo
    assert cli.main(["trigger", "--event", str(event(body="No report here."))]) == 0
    assert out.read_text().splitlines()[0] == "reports=" and "ships=false" in out.read_text()


def test_a_merge_that_names_a_report_without_a_replay_case_still_reaches_the_bot_with_the_reason(merged_repo):
    repo, event, out = merged_repo
    (repo / CASE).unlink()
    git(repo, "commit", "-qam", "drop the case")
    assert cli.main(["trigger", "--event", str(event())]) == 0
    lines = out.read_text().splitlines()
    assert lines[0] == "reports=7,12" and lines[2] == "ships=false" and "no replay case" in lines[3]


def test_the_proof_runs_on_the_first_parent_and_the_merge(merged_repo, monkeypatch):
    repo, event, out = merged_repo
    seen = {}
    monkeypatch.setattr(cli, "prove", lambda cases, before, after: seen.update(
        cases=cases, before=git(before, "rev-parse", "HEAD"), after=after) or Proof(True, "proved"))
    assert cli.main(["prove", "--event", str(event())]) == 0
    assert out.read_text().splitlines() == ["qualified=true", "why=proved"]
    assert seen == {"cases": (CASE,), "before": git(repo, "rev-parse", "HEAD^1"), "after": repo}
    assert git(repo, "worktree", "list").count("\n") == 0


@pytest.mark.parametrize("proof", [Proof(False, "card-vanishes is green, not red, before the fix"),
                                   Proof(False, "card-vanishes is error, not red, before the fix")])
def test_a_fix_whose_replay_is_not_red_then_green_does_not_qualify_and_says_why(merged_repo, monkeypatch, proof):
    _, event, out = merged_repo
    monkeypatch.setattr(cli, "prove", lambda *a: proof)
    assert cli.main(["prove", "--event", str(event())]) == 0
    assert out.read_text().splitlines() == ["qualified=false", f"why={proof.why}"]


@pytest.mark.parametrize("ships, trigger_why, gate_result, qualified, gate_why, held", [
    ("true", "", "success", "true", "", None),
    ("false", "no replay case", "skipped", "", "", "no replay case"),
    ("true", "", "failure", "", "", "the replay proof did not finish"),
    ("true", "", "cancelled", "", "", "the replay proof did not finish"),
    ("true", "", "success", "false", "x is green, not red, before the fix", "x is green, not red, before the fix"),
    ("true", "", "success", "false", "", "the replay proof did not pass"),
])
def test_a_named_report_is_held_with_a_reason_unless_the_release_may_go_on(ships, trigger_why, gate_result,
                                                                          qualified, gate_why, held):
    assert cli.held_reason(ships, trigger_why, gate_result, qualified, gate_why) == held


def held_argv(tmp_path, **over):
    args = {"--ships": "true", "--trigger-why": "", "--gate-result": "success", "--gate-qualified": "true",
            "--gate-why": "", **over}
    return [*parts(tmp_path, None, None), *[x for kv in args.items() for x in kv]]


def test_a_held_fix_writes_the_reason_for_each_report_without_waiting_for_any_build(tmp_path, capsys):
    argv = held_argv(tmp_path, **{"--gate-result": "failure"})
    assert cli.main(argv) == 1
    out = capsys.readouterr().out
    assert "::error::report 12: not released, the replay proof did not finish" in out and "::error::report 7:" in out
    saved = json.loads((tmp_path / "release-result.json").read_text())
    assert saved["held"] == "the replay proof did not finish" and saved["builds"] == {} and saved["failed"] is None
