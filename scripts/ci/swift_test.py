#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

RUNTIME_VERSION = re.compile(r"\.iOS-(\d+(?:-\d+)*)$")
DEFAULT_BASELINE = Path(__file__).resolve().parents[2] / "apps" / "apple" / ".swift-test-baseline.json"


@dataclass(frozen=True)
class Failure:
    test_id: str
    text: str


@dataclass(frozen=True)
class Outcome:
    name: str
    passed: int
    failed: int
    skipped: int
    failures: tuple[Failure, ...]
    known: dict[str, str]

    @property
    def ran(self) -> int:
        return self.passed + self.failed

    @property
    def new_failures(self) -> tuple[Failure, ...]:
        return tuple(f for f in self.failures if f.test_id not in self.known)

    @property
    def known_failures(self) -> tuple[Failure, ...]:
        return tuple(f for f in self.failures if f.test_id in self.known)

    @property
    def unattributed(self) -> int:
        return max(0, self.failed - len({f.test_id for f in self.failures}))

    @property
    def fixed_known(self) -> tuple[str, ...]:
        failing = {f.test_id for f in self.failures}
        return tuple(sorted(test_id for test_id in self.known if test_id not in failing))

    @property
    def ok(self) -> bool:
        return self.ran > 0 and not self.new_failures and not self.unattributed


def parse_summary(name: str, summary: dict, known: dict[str, str] | None = None) -> Outcome:
    failures = tuple(
        Failure(
            test_id=item.get("testIdentifierString") or item.get("testName", "?"),
            text=item.get("failureText", "").strip(),
        )
        for item in summary.get("testFailures", [])
    )
    return Outcome(
        name=name,
        passed=int(summary.get("passedTests", 0)),
        failed=int(summary.get("failedTests", 0)),
        skipped=int(summary.get("skippedTests", 0)),
        failures=failures,
        known=known or {},
    )


def load_baseline(path: Path) -> dict[str, dict[str, str]]:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8-sig"))


FINISHED_TEST = re.compile(
    r"^\S+\s+Test (?P<name>(?!case passing ).+?)(?: with \d+ test cases?)? (?P<verdict>passed|failed) after "
)
ISSUE = re.compile(r"^\S+\s+Test (?P<name>.+?) recorded an issue(?: .*?)? at (?P<where>\S+?): (?P<text>.*)$")
SKIPPED_TEST = re.compile(r"^\S+\s+Test .+? skipped")


def parse_swift_testing_log(
    name: str, log: str, known: dict[str, str] | None = None, exit_code: int = 0
) -> Outcome:
    verdicts: dict[str, str] = {}
    first_issue: dict[str, str] = {}
    skipped = 0
    for line in log.splitlines():
        if match := ISSUE.match(line):
            first_issue.setdefault(match["name"], f"{match['where']}: {match['text']}".strip())
        elif match := FINISHED_TEST.match(line):
            verdicts[match["name"]] = "failed" if match["verdict"] == "failed" or verdicts.get(match["name"]) == "failed" else "passed"
        elif SKIPPED_TEST.match(line):
            skipped += 1
    failures = tuple(Failure(test, first_issue.get(test, "")) for test, verdict in verdicts.items() if verdict == "failed")
    unexplained = 1 if exit_code != 0 and not failures else 0
    return Outcome(name, len(verdicts) - len(failures), len(failures) + unexplained, skipped, failures, known or {})


def read_result(path: Path, baseline: dict[str, dict[str, str]]) -> Outcome:
    name = path.stem
    known = baseline.get(name)
    if path.suffix == ".log":
        exit_file = path.with_suffix(".exit")
        exit_code = int(exit_file.read_text(encoding="utf-8-sig").strip() or 0) if exit_file.exists() else 0
        return parse_swift_testing_log(name, path.read_text(encoding="utf-8-sig", errors="replace"), known, exit_code)
    proc = subprocess.run(
        ["xcrun", "xcresulttool", "get", "test-results", "summary", "--path", str(path), "--compact"],
        capture_output=True, text=True, timeout=300, check=False,
    )
    if proc.returncode != 0:
        raise SystemExit(f"swift_test: xcresulttool failed on {path}: {proc.stderr.strip()}")
    return parse_summary(name, json.loads(proc.stdout), known)


def render(outcomes: list[Outcome]) -> str:
    lines = ["| suite | passed | failed | known red | skipped | result |", "|---|---:|---:|---:|---:|---|"]
    for o in outcomes:
        lines.append(
            f"| {o.name} | {o.passed} | {len(o.new_failures) + o.unattributed} | {len(o.known_failures)} "
            f"| {o.skipped} | {'pass' if o.ok else 'FAIL'} |"
        )
    for o in outcomes:
        if o.new_failures or o.unattributed:
            lines.append("")
            lines.append(f"Failing in {o.name}:")
            lines.extend(f"- {f.test_id}: {f.text}" for f in o.new_failures)
            if o.unattributed:
                lines.append(f"- {o.unattributed} failed without a named test (host crash or build step)")
        if o.known_failures:
            lines.append("")
            lines.append(f"Known red in {o.name} (apps/apple/.swift-test-baseline.json):")
            lines.extend(f"- {f.test_id}: {o.known[f.test_id]}" for f in o.known_failures)
        if o.fixed_known:
            lines.append("")
            lines.append(f"No longer failing in {o.name}, delete from the baseline:")
            lines.extend(f"- {test_id}" for test_id in o.fixed_known)
    return "\n".join(lines)


def report(bundles: list[Path], baseline_path: Path) -> int:
    baseline = load_baseline(baseline_path)
    outcomes = [read_result(path, baseline) for path in bundles if path.suffix != ".exit"]
    text = render(outcomes)
    print(text)
    summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_file:
        with open(summary_file, "a", encoding="utf-8") as handle:
            handle.write(text + "\n")
    for o in outcomes:
        if o.ran == 0:
            print(f"::error::no test ran in {o.name}")
        for test_id in o.fixed_known:
            print(f"::warning::{test_id} passes in {o.name}; delete it from apps/apple/.swift-test-baseline.json")
    return 0 if all(o.ok for o in outcomes) else 1


def runtime_version(runtime: str) -> tuple[int, ...]:
    match = RUNTIME_VERSION.search(runtime)
    return tuple(int(part) for part in match.group(1).split("-")) if match else ()


def pick_simulator(devices_by_runtime: dict[str, list[dict]]) -> str:
    for runtime in sorted(devices_by_runtime, key=runtime_version, reverse=True):
        if not runtime_version(runtime):
            continue
        phones = [d for d in devices_by_runtime[runtime]
                  if d.get("isAvailable") and d.get("name", "").startswith("iPhone")]
        phones.sort(key=lambda d: (d.get("state") != "Booted", d["name"]))
        if phones:
            return phones[0]["udid"]
    raise SystemExit("swift_test: no available iPhone simulator on this machine")


def boot_simulator() -> str:
    listing = subprocess.run(["xcrun", "simctl", "list", "devices", "available", "--json"],
                             capture_output=True, text=True, timeout=120, check=True)
    udid = pick_simulator(json.loads(listing.stdout)["devices"])
    subprocess.run(["xcrun", "simctl", "bootstatus", udid, "-b"], stdout=sys.stderr, timeout=600, check=True)
    return udid


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="swift_test")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("simulator", help="boot the newest available iPhone simulator and print its UDID")
    rep = commands.add_parser("report", help="summarise .xcresult bundles and swift test logs; fail on a new failure or an absent run")
    rep.add_argument("bundles", nargs="+", type=Path)
    rep.add_argument("--baseline", type=Path, default=DEFAULT_BASELINE)
    args = parser.parse_args(argv)
    if args.command == "simulator":
        print(boot_simulator())
        return 0
    return report(args.bundles, args.baseline)


if __name__ == "__main__":
    raise SystemExit(main())
