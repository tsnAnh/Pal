from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from .case import Case, Layer

REPO = Path(__file__).resolve().parents[2]
RED_MARK = "replay red:"
SWIFT_DRIVER = Path("Tests/PalKitTests/ReplayCaseTests.swift")
SERVER_DRIVERS = (Path("tests/replay/server_cases.py"), Path("tests/replay/test_server_cases.py"),
                  Path("tests/tui_gateway/test_replay_typed_cases.py"))
TAP_RUNNER = REPO / "scripts/problem_replay/tap-replay"
PAL_KIT_DIRS = ("apps/apple/Packages/PalKit", "apps/ios/Packages/PalKit")
TIMEOUT_SECONDS = 3600


class Outcome(StrEnum):
    RED = "red"
    GREEN = "green"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class Result:
    outcome: Outcome
    detail: str


def classify_swift(output: str) -> Result:
    ran = re.search(r"Test run with (\d+) tests?(?: in \d+ suites?)? (passed|failed)", output)
    if not ran:
        return Result(Outcome.ERROR, "swift test did not run the replay (build error or no matching test)")
    if ran[2] == "passed":
        return Result(Outcome.GREEN, f"{ran[1]} replay test(s) passed")
    reds = [line.strip() for line in output.splitlines() if RED_MARK in line]
    if not reds:
        return Result(Outcome.ERROR, "the replay test failed without a red marker")
    return Result(Outcome.RED, reds[0][reds[0].index(RED_MARK):])


def classify_pytest(output: str) -> Result:
    summary = re.search(r"Summary: .*?(\d+) tests? passed, (\d+) failed", output)
    reds = [line for line in output.splitlines() if RED_MARK in line]
    if summary and int(summary[2]) and reds:
        return Result(Outcome.RED, reds[0][reds[0].index(RED_MARK):].strip())
    if summary and int(summary[1]) and not int(summary[2]):
        return Result(Outcome.GREEN, f"{summary[1]} replay test(s) passed")
    return Result(Outcome.ERROR, "the test run gave neither a clean pass nor a red marker")


def _tail(output: str, lines: int = 12) -> str:
    return "\n".join(output.strip().splitlines()[-lines:])


@contextmanager
def _overlay(source: Path, target: Path) -> Iterator[None]:
    original = target.read_bytes() if target.exists() else None
    if original == source.read_bytes():
        yield
        return
    made = [p for p in (target.parent, *target.parent.parents) if not p.exists()]
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        shutil.copyfile(source, target)
        yield
    finally:
        if original is not None:
            target.write_bytes(original)
        else:
            target.unlink(missing_ok=True)
            for directory in made:
                if directory.is_dir() and not any(directory.iterdir()):
                    directory.rmdir()


def _command(args: list[str], cwd: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, cwd=cwd, env={**os.environ, **env}, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=TIMEOUT_SECONDS, check=False)


def _run_swift(case_dir: Path, tree: Path) -> Result:
    kit = next((tree / d for d in PAL_KIT_DIRS if (tree / d).is_dir()), None)
    if kit is None:
        return Result(Outcome.ERROR, "the tree has no PalKit package")
    with _overlay(REPO / PAL_KIT_DIRS[0] / SWIFT_DRIVER, kit / SWIFT_DRIVER):
        done = _command(["swift", "test", "--filter", "ReplayCaseTests"], kit, {"PAL_REPLAY_CASES": str(case_dir)})
    result = classify_swift(done.stdout + done.stderr)
    return result if result.outcome is not Outcome.ERROR else Result(Outcome.ERROR, _tail(done.stdout + done.stderr))


def _run_server(case_dir: Path, tree: Path) -> Result:
    case = next(case_dir.glob("*.json"))
    pending = Path("tests/replay/pending") / case.name
    with ExitStack() as overlays:
        for driver in SERVER_DRIVERS:
            overlays.enter_context(_overlay(REPO / driver, tree / driver))
        overlays.enter_context(_overlay(case, tree / pending))
        done = _command(["scripts/run_tests.sh", *map(str, SERVER_DRIVERS[1:]), "-q"], tree, {})
    result = classify_pytest(done.stdout + done.stderr)
    return result if result.outcome is not Outcome.ERROR else Result(Outcome.ERROR, _tail(done.stdout + done.stderr))


def _run_tap(case_dir: Path, tree: Path) -> Result:
    done = _command([str(TAP_RUNNER), "--tree", str(tree)], REPO, {})
    last = (done.stdout.strip().splitlines() or [""])[-1]
    word = last.split(" ", 1)[0]
    outcome = {"RED": Outcome.RED, "GREEN": Outcome.GREEN}.get(word, Outcome.ERROR)
    detail = last.split(" ", 1)[1] if " " in last else ""
    return Result(outcome, detail or (_tail(done.stdout + done.stderr) if outcome is Outcome.ERROR else ""))


RUNNERS = {Layer.TIMELINE: _run_swift, Layer.SERVER: _run_server, Layer.TAP: _run_tap}


def run_case(case: Case, tree: Path) -> Result:
    with tempfile.TemporaryDirectory(prefix="replay-case-") as scratch:
        path = case.write(Path(scratch))
        try:
            return RUNNERS[case.layer](path.parent, tree.resolve())
        except (RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
            return Result(Outcome.ERROR, f"{type(exc).__name__}: {exc}")
