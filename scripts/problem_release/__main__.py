from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from collections.abc import Sequence
from pathlib import Path

from . import mac, notify, testflight
from .fix import fix_of
from .proof import prove
from .result import NAME, Result
from .retry import StepFailed, twice

REPO = Path(__file__).resolve().parents[2]
GIT_TIMEOUT_SECONDS = 600


def _git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, text=True, encoding="utf-8", errors="replace", check=True,
                          timeout=GIT_TIMEOUT_SECONDS).stdout


def _output(values: dict[str, str]) -> None:
    lines = "".join(f"{k}={v}\n" for k, v in values.items())
    if path := os.environ.get("GITHUB_OUTPUT"):
        with open(path, "a", encoding="utf-8") as out:
            out.write(lines)
    print(lines, end="")


def gate(args: argparse.Namespace) -> int:
    pull = json.loads(args.event.read_text(encoding="utf-8-sig"))["pull_request"]
    merge = pull["merge_commit_sha"]
    before = f"{merge}^1"
    fix = fix_of(pull, _git("diff", "--name-only", before, merge).split())
    if fix is None:
        _output({"qualified": "false"})
        print("this merge fixes no report that ships in the apps: nothing is released", file=sys.stderr)
        return 0
    with tempfile.TemporaryDirectory(prefix="problem-release-") as scratch:
        tree = Path(scratch) / "before"
        _git("worktree", "add", "--detach", str(tree), before)
        try:
            proof = prove(fix.cases, tree, REPO)
        finally:
            _git("worktree", "remove", "--force", str(tree))
    print(proof.why, file=sys.stderr)
    _output({"qualified": str(proof.ok).lower(), "reports": ",".join(map(str, fix.reports)), "fix": merge})
    return 0


def _part(path: Path, platform: str, build: str | None, failed: str | None) -> None:
    path.write_text(json.dumps({"platform": platform, "build": build, "failed": failed}) + "\n", encoding="utf-8")


def _credentials(args: argparse.Namespace) -> testflight.Credentials | None:
    if args.asc_key_file is None:
        return None
    return testflight.Credentials(args.asc_key_file, args.asc_key_id, args.asc_issuer_id)


def run_testflight(args: argparse.Namespace) -> int:
    credentials = _credentials(args)
    if credentials is None:
        print("the processing state needs an App Store Connect API key (--asc-key-file, --asc-key-id, "
              "--asc-issuer-id)", file=sys.stderr)
        return 2

    def attempt() -> str:
        number = time.strftime("%y%m%d.%H%M", time.gmtime())
        testflight.upload(number, credentials)
        testflight.wait_installable(testflight.check_build(credentials, number))
        return number

    try:
        build = twice(attempt, lambda: time.sleep(61))
    except StepFailed as failure:
        _part(args.out, "ios", None, failure.step)
        return 1
    _part(args.out, "ios", build, None)
    return 0


def run_mac(args: argparse.Namespace) -> int:
    try:
        build = mac.released(args.fix)
    except StepFailed as failure:
        _part(args.out, "mac", None, failure.step)
        return 1
    _part(args.out, "mac", build, None)
    return 0


def combine(args: argparse.Namespace) -> int:
    parts = {}
    for platform, path in (("mac", args.mac), ("ios", args.ios)):
        parts[platform] = json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {
            "build": None, "failed": f"{platform} release did not finish"}
    builds = {p: v["build"] for p, v in parts.items() if v["build"]}
    failed = next((v["failed"] for v in parts.values() if v["failed"]), None)
    reports = tuple(int(n) for n in args.reports.split(","))
    Result(args.fix, reports, builds, failed).write(args.out / NAME)
    for number in reports if failed else ():
        print(f"::error::report {number}: {failed} failed after one retry")
    return 1 if failed else 0


def run_notify(args: argparse.Namespace) -> int:
    url, secret = os.environ.get("PROBLEM_RELEASE_URL", ""), os.environ.get("PROBLEM_RELEASE_SECRET", "")
    if not url or not secret:
        print("::error::the bot cannot be told: PROBLEM_RELEASE_URL and PROBLEM_RELEASE_SECRET are not set",
              file=sys.stderr)
        return 2
    if not notify.post(url, secret, args.run):
        print(f"::error::the bot did not take the news of run {args.run}", file=sys.stderr)
        return 1
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m scripts.problem_release")
    sub = parser.add_subparsers(dest="command", required=True)
    one = sub.add_parser("gate", help="Decide from the merged pull request whether a report fix is released.")
    one.add_argument("--event", type=Path, required=True)
    one.set_defaults(handler=gate)
    two = sub.add_parser("testflight", help="Build, upload and wait until the build can be installed.")
    two.add_argument("--asc-key-file", type=Path)
    two.add_argument("--asc-key-id")
    two.add_argument("--asc-issuer-id")
    two.add_argument("--out", type=Path, required=True)
    two.set_defaults(handler=run_testflight)
    three = sub.add_parser("mac", help="Wait for the Mac release that holds the fix.")
    three.add_argument("--fix", required=True)
    three.add_argument("--out", type=Path, required=True)
    three.set_defaults(handler=run_mac)
    four = sub.add_parser("result", help="Join both platforms into the result the bot reads.")
    four.add_argument("--fix", required=True)
    four.add_argument("--reports", required=True)
    four.add_argument("--mac", type=Path, required=True)
    four.add_argument("--ios", type=Path, required=True)
    four.add_argument("--out", type=Path, required=True, help="Directory that receives release-result.json.")
    four.set_defaults(handler=combine)
    five = sub.add_parser("notify", help="Tell the bot's problem-release route that this run finished.")
    five.add_argument("--run", type=int, required=True)
    five.set_defaults(handler=run_notify)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    return args.handler(args)


if __name__ == "__main__":
    sys.exit(main())
