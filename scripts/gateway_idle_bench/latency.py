from __future__ import annotations

import argparse
import json
import queue
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Sequence
from pathlib import Path

from scripts.gateway_idle_bench import cli

SAMPLE_GAP_S = 3.0
EVENT_TIMEOUT_S = 15.0

WRITE_SESSION = (
    "import sqlite3, sys, time\n"
    "conn = sqlite3.connect(sys.argv[1], timeout=30)\n"
    "conn.execute('UPDATE sessions SET title = ? WHERE id = (SELECT id FROM sessions LIMIT 1)', (sys.argv[2],))\n"
    "conn.commit()\n"
    "print(time.time(), flush=True)\n")
EDIT_SKILL = (
    "import pathlib, sys, time\n"
    "skill = pathlib.Path(sys.argv[1])\n"
    "skill.mkdir(parents=True)\n"
    "(skill / 'SKILL.md').write_text('---\\nname: ' + skill.name + '\\ndescription: latency probe\\n---\\n')\n"
    "print(time.time(), flush=True)\n")


def pump(stream, lines: queue.Queue) -> None:
    for line in stream:
        lines.put(line.strip())


def next_event(lines: queue.Queue, kind: str, after: float) -> float | None:
    deadline = time.monotonic() + EVENT_TIMEOUT_S
    while (remaining := deadline - time.monotonic()) > 0:
        try:
            line = lines.get(timeout=remaining)
        except queue.Empty:
            return None
        parts = line.split()
        if len(parts) == 3 and parts[0] == "EVENT" and parts[1] == kind and float(parts[2]) >= after:
            return float(parts[2])
    return None


def written_at(code: str, *args: str, env: dict, cwd: Path, python: str) -> float:
    done = subprocess.run([python, "-c", code, *args], env=env, cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=60, check=True)
    return float(done.stdout.strip().splitlines()[-1])


def summarize(samples: list[float]) -> dict:
    if not samples:
        return {"n": 0}
    ordered = sorted(samples)
    return {"n": len(ordered), "median_ms": round(statistics.median(ordered) * 1000),
            "p90_ms": round(ordered[min(len(ordered) - 1, int(len(ordered) * 0.9))] * 1000),
            "max_ms": round(ordered[-1] * 1000)}


def measure(args: argparse.Namespace, root: Path) -> dict:
    layout = cli.make_layout(root, 0)
    cli.seed_profiles(args, layout)
    gateway = cli.Gateway(args, layout)
    listener = None
    try:
        gateway.wait_ready(args.profiles, args.ready_timeout)
        listener = subprocess.Popen(gateway.attach_command(args, "--listen"), env=gateway.attach_env(),
                                    cwd=layout.work, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True)
        lines: queue.Queue = queue.Queue()
        threading.Thread(target=pump, args=(listener.stdout, lines), daemon=True).start()
        if lines.get(timeout=cli.ATTACH_TIMEOUT_S) != "READY":
            raise RuntimeError("listener did not attach")
        time.sleep(args.warmup)
        env = cli.scrubbed_env(layout)
        env["PYTHONPATH"] = str(cli.REPO_ROOT)
        results: dict[str, list[float]] = {"sessions.changed": [], "skills.changed": []}
        for index in range(args.samples):
            wrote = written_at(WRITE_SESSION, str(layout.hermes_home / "state.db"), f"latency-{index}",
                               env=env, cwd=layout.work, python=args.python)
            if (seen := next_event(lines, "sessions.changed", wrote)) is not None:
                results["sessions.changed"].append(seen - wrote)
            time.sleep(SAMPLE_GAP_S)
            wrote = written_at(EDIT_SKILL, str(layout.hermes_home / "skills" / f"latency-{index}"),
                               env=env, cwd=layout.work, python=args.python)
            if (seen := next_event(lines, "skills.changed", wrote)) is not None:
                results["skills.changed"].append(seen - wrote)
            time.sleep(SAMPLE_GAP_S)
        return {event: summarize(values) for event, values in results.items()}
    finally:
        if listener is not None:
            listener.kill()
            listener.wait(timeout=10)
        gateway.stop(args.stop_timeout)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Delivery latency of sessions.changed and skills.changed to a real WebSocket client.")
    parser.add_argument("--profiles", type=cli.positive_int, default=25)
    parser.add_argument("--samples", type=cli.positive_int, default=16)
    parser.add_argument("--warmup", type=cli.positive_float, default=20.0)
    parser.add_argument("--sessions", type=cli.positive_int, default=40)
    parser.add_argument("--messages", type=cli.positive_int, default=6)
    parser.add_argument("--meta-rows", type=cli.non_negative_int, default=2000)
    parser.add_argument("--heavy-meta-rows", type=cli.non_negative_int, default=7000)
    parser.add_argument("--meta-value-bytes", type=cli.positive_int, default=3000)
    parser.add_argument("--python", default=cli.default_python())
    parser.set_defaults(stacks=False, stack_hz=20.0)
    parser.add_argument("--ready-timeout", type=cli.positive_float, default=240.0)
    parser.add_argument("--stop-timeout", type=cli.positive_float, default=45.0)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = Path(tempfile.mkdtemp(prefix="gateway-latency-"))
    try:
        with cli.interruptible():
            print(json.dumps(measure(args, root)), flush=True)
    except KeyboardInterrupt:
        return 130
    finally:
        import shutil
        shutil.rmtree(root, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
