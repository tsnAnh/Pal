"""Script of the bot's ``problem-release`` webhook route: run ``hermes diag problem released`` for the run named in the event.

Copy this file to ``HERMES_HOME/scripts/problem-release.py`` (a symlink is refused by the route), then create the route once::

    hermes webhook subscribe problem-release --route-profile <bot> --script problem-release.py \
        --prompt "{script_output}" --deliver <platform> --deliver-chat-id <owner chat> --deliver-only

The release workflow signs the event with the route's secret (repository secrets PROBLEM_RELEASE_URL and
PROBLEM_RELEASE_SECRET). Whatever the command prints is what the owner is told; it always exits 0 so a failure is told too.
"""

from __future__ import annotations

import json
import subprocess
import sys

TIMEOUT_SECONDS = 300
MAX_CHARS = 1000


def main() -> int:
    run = json.load(sys.stdin).get("run")
    if not isinstance(run, int):
        print("problem release: the event names no run")
        return 0
    try:
        done = subprocess.run([sys.executable, "-m", "hermes_cli.main", "diag", "problem", "released", "--run", str(run)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=TIMEOUT_SECONDS, check=False)
        said = (done.stdout or done.stderr).strip()
    except subprocess.TimeoutExpired:
        said = ""
    print(said[-MAX_CHARS:] or f"problem release: run {run} gave no result")
    return 0


if __name__ == "__main__":
    sys.exit(main())
