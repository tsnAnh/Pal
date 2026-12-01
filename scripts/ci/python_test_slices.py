from __future__ import annotations

SLICE_COUNT = 20
KNOWN_FAILURES = "tests/ci/known_failures.json"

NOT_RUN: dict[str, str] = {
    "tests/docker": "builds and runs the Docker image; needs a Docker daemon and a prebuilt image that no job here provides",
    "tests/e2e": "drives real installers, upgrade sandboxes, tmux and TUI processes; on a hosted ubuntu runner 6 of 8 slices lost the runner (SIGTERM) and 8 of 25 files failed in the one that finished",
    "tests/integration": "downloads the managed runtime from the network, which no hosted job here allows",
}


def slice_numbers() -> list[int]:
    return list(range(1, SLICE_COUNT + 1))
