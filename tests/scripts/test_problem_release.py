"""scripts/problem_release: a merged report fix is released once, retried once, and named when it fails."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from scripts.problem_release import Proof, StepFailed, fix_of, prove, twice
from scripts.problem_release import __main__ as cli
from scripts.problem_release import mac, testflight
from scripts.problem_replay.case import Case, Layer
from scripts.problem_replay.run import Outcome, Result

CASE = "tests/replay/cases/card-vanishes.json"
APP = "apps/apple/App/Chat.swift"
MERGED = {"merged": True, "base": {"ref": "main"}, "body": "Fixes a bug.\n\nProblem-report: 12\nProblem-report: #7\n"}


def test_a_merged_fix_names_its_reports_and_ships_an_app_change_with_its_replay_case():
    got = fix_of(MERGED, [APP, CASE, "README.md"])
    assert (got.reports, got.cases) == ((7, 12), (CASE,))


@pytest.mark.parametrize("pull, changed", [
    ({**MERGED, "merged": False}, [APP, CASE]),
    ({**MERGED, "base": {"ref": "dev"}}, [APP, CASE]),
    ({**MERGED, "body": "Fixes a bug that no sender reported."}, [APP, CASE]),
    ({**MERGED, "body": "see Problem-report: 12 and more"}, [APP, CASE]),
    ({**MERGED, "body": None}, [APP, CASE]),
    (MERGED, [APP]),
    (MERGED, [CASE]),
    (MERGED, ["tests/replay/cases/notes.md", APP]),
], ids=["unmerged", "other-base", "no-report", "report-inside-prose", "no-body", "no-case", "no-app", "case-not-json"])
def test_a_merge_that_fixes_no_report_in_the_apps_releases_nothing(pull, changed):
    assert fix_of(pull, changed) is None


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
            "--ios", str(tmp_path / "part-ios.json"), "--out", str(tmp_path)]


def test_both_builds_make_a_result_without_a_failure(tmp_path, capsys):
    argv = parts(tmp_path, {"build": "1.1", "failed": None}, {"build": "1.2", "failed": None})
    assert cli.main(argv) == 0
    assert json.loads((tmp_path / "release-result.json").read_text()) == {
        "fix": "f" * 40, "reports": [12, 7], "builds": {"mac": "1.1", "ios": "1.2"}, "failed": None}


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


def test_the_merge_event_of_a_proven_report_fix_starts_the_release(merged_repo, monkeypatch):
    repo, event, out = merged_repo
    seen = {}
    monkeypatch.setattr(cli, "prove", lambda cases, before, after: seen.update(
        cases=cases, before=git(before, "rev-parse", "HEAD"), after=after) or Proof(True, "proved"))
    assert cli.main(["gate", "--event", str(event())]) == 0
    sha = git(repo, "rev-parse", "HEAD")
    assert out.read_text().splitlines() == ["qualified=true", "reports=7,12", f"fix={sha}"]
    assert seen == {"cases": (CASE,), "before": git(repo, "rev-parse", "HEAD^1"), "after": repo}
    assert git(repo, "worktree", "list").count("\n") == 0


def test_a_merge_that_fixes_no_report_uploads_nothing_and_proves_nothing(merged_repo, monkeypatch):
    _, event, out = merged_repo
    monkeypatch.setattr(cli, "prove", lambda *a: pytest.fail("proof must not run"))
    assert cli.main(["gate", "--event", str(event(body="No report here."))]) == 0
    assert out.read_text() == "qualified=false\n"


def test_a_fix_whose_replay_is_not_red_then_green_does_not_qualify(merged_repo, monkeypatch):
    _, event, out = merged_repo
    monkeypatch.setattr(cli, "prove", lambda *a: Proof(False, "card-vanishes is green, not red, before the fix"))
    assert cli.main(["gate", "--event", str(event())]) == 0
    assert out.read_text().splitlines()[0] == "qualified=false"


CREDENTIALS = testflight.Credentials(Path("key.p8"), "KEYID1", "issuer-1")


def release_with(waits, uploads=None):
    """Run testflight.release with fakes; *waits* is what each wait does (an exception is raised, None passes)."""
    sent, checked, pauses = [], [], []
    numbers = iter(["261225.1200", "261225.1202"])
    waits = iter(waits)

    def send(number, _):
        sent.append(number)
        if uploads and (failure := uploads.pop(0)):
            raise failure

    def check(_, number):
        checked.append(number)
        return lambda: None

    def wait(_):
        if outcome := next(waits):
            raise outcome

    build = testflight.release(CREDENTIALS, stamp=lambda: next(numbers), send=send, check=check, wait=wait,
                               pause=pauses.append)
    return build, sent, checked, pauses


def test_a_build_still_processing_is_checked_again_and_never_uploaded_twice():
    build, sent, checked, pauses = release_with([testflight.ProcessingTimeout(), None])
    assert (build, sent, checked, pauses) == ("261225.1200", ["261225.1200"], ["261225.1200"] * 2, [])


def test_a_build_apple_refused_is_replaced_by_a_new_upload_in_a_later_minute():
    build, sent, _, pauses = release_with([StepFailed("processing"), None])
    assert (build, sent, pauses) == ("261225.1202", ["261225.1200", "261225.1202"], [testflight.RENUMBER_SECONDS])


def test_a_failed_upload_is_retried_once_with_a_new_build():
    build, sent, _, _ = release_with([None], uploads=[StepFailed("upload")])
    assert (build, sent) == ("261225.1202", ["261225.1200", "261225.1202"])


def test_a_build_that_never_finishes_processing_fails_the_processing_step_after_one_recheck():
    with pytest.raises(StepFailed) as failure:
        release_with([testflight.ProcessingTimeout(), testflight.ProcessingTimeout()])
    assert failure.value.step == "processing"


def test_the_time_limits_of_both_attempts_fit_inside_their_jobs():
    import re
    text = (Path(__file__).resolve().parents[2] / ".github/workflows/release-fix.yml").read_text()
    jobs = {name: {"timeout-minutes": int(minutes)} for name, minutes in
            re.findall(r"^  (\w+):\n(?:    .*\n)*?    timeout-minutes: (\d+)", text, re.MULTILINE)}
    setup = 15 * 60
    one_build = testflight.UPLOAD_TIMEOUT_SECONDS + testflight.PROCESSING_TIMEOUT_SECONDS
    assert 2 * one_build + testflight.RENUMBER_SECONDS + setup <= jobs["testflight"]["timeout-minutes"] * 60
    waiting = mac.APPEAR_ATTEMPTS * mac.APPEAR_SECONDS + 2 * mac.WATCH_TIMEOUT_SECONDS
    assert waiting + setup <= jobs["mac"]["timeout-minutes"] * 60
