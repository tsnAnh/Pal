from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts" / "ci"))
import refresh_slice_weights as refresh

LOG = (
    "2026-12-03T06:42:20.5703638Z \x1b[32m[  0.5% |    16/~3184 | ✓29 | ✗ 0] ✓ tests/scripts/test_probe.py (29✓, 97.4s)\x1b[0m\n"
    "2026-12-03T06:42:21.0000000Z [  0.6% |    17/~3184 | ✓30 | ✗ 1] ✗ tests/tools/test_red.py (1✓ 1✗, 12.0s)\n"
    "2026-12-03T06:52:51.5053628Z === Summary: 2 files, 30 tests passed in 728.4s (4 workers) ===\n"
    "2026-12-03T06:52:51.5060000Z     167.09s  tests/gateway/test_pre_command_in_gateway.py\n"
)


def test_a_log_yields_the_seconds_of_every_file_the_runner_printed():
    assert refresh.file_seconds(LOG) == {"tests/scripts/test_probe.py": 97.4, "tests/tools/test_red.py": 12.0}


def test_a_weight_is_the_median_over_runs_and_files_below_the_minimum_are_left_to_the_default():
    runs = [
        {"tests/a.py": 10.0, "tests/b.py": 3.0, "tests/c.py": 5.0},
        {"tests/a.py": 90.0, "tests/b.py": 4.0},
        {"tests/a.py": 12.0, "tests/b.py": 3.0},
    ]
    assert refresh.median_weights(runs) == {"tests/a.py": 12.0, "tests/c.py": 5.0}
