#!/usr/bin/env python3
"""Rewrite tests/ci/slice_weights.json from the per-file times of finished CI runs.

    python3 scripts/ci/refresh_slice_weights.py RUN_ID [RUN_ID ...]

Each run's `tests (I/N)` jobs print one line per test file; the weight of a file is its median
over the runs (one contended run must not move it), kept when it reaches MIN_SECONDS. Files
below it count as the runner's default.
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import subprocess
from pathlib import Path

WEIGHTS = Path(__file__).resolve().parents[2] / "tests" / "ci" / "slice_weights.json"
MIN_SECONDS = 4.0
GH_TIMEOUT = 300
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
FILE_LINE = re.compile(r"\] \S (tests/\S+\.py) \(.*?, ([\d.]+)s\)")


def file_seconds(log: str) -> dict[str, float]:
    return {match[1]: float(match[2]) for match in FILE_LINE.finditer(ANSI.sub("", log))}


def median_weights(runs: list[dict[str, float]]) -> dict[str, float]:
    seen: dict[str, list[float]] = {}
    for run in runs:
        for name, seconds in run.items():
            seen.setdefault(name, []).append(seconds)
    medians = {name: statistics.median(times) for name, times in seen.items()}
    return {name: round(median, 1) for name, median in sorted(medians.items()) if median >= MIN_SECONDS}


def gh(*args: str) -> str:
    return subprocess.run(("gh", *args), stdout=subprocess.PIPE, text=True, encoding="utf-8",
                          stdin=subprocess.DEVNULL, timeout=GH_TIMEOUT, check=True).stdout


def run_seconds(run_id: str) -> dict[str, float]:
    jobs = json.loads(gh("run", "view", run_id, "--json", "jobs"))["jobs"]
    seconds: dict[str, float] = {}
    for job in jobs:
        if job["name"].startswith("tests ("):
            seconds.update(file_seconds(gh("api", "--allow-escape-sequences", f"repos/{{owner}}/{{repo}}/actions/jobs/{job['databaseId']}/logs")))
    if not seconds:
        raise SystemExit(f"run {run_id} printed no per-file times")
    return seconds


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("runs", nargs="+")
    weights = median_weights([run_seconds(run_id) for run_id in parser.parse_args().runs])
    WEIGHTS.write_text(json.dumps(weights, indent=2) + "\n", encoding="utf-8")
    print(f"{len(weights)} files weighted, written to {WEIGHTS}")


if __name__ == "__main__":
    main()
