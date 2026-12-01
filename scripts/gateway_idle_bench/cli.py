from __future__ import annotations

import argparse
import contextlib
import json
import os
import shutil
import signal
import socket
import statistics
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

import psutil

from scripts.gateway_idle_bench import report
from scripts.gateway_idle_bench.child import CONTROL_FD_ENV, OUT_DIR_ENV, SITECUSTOMIZE_SOURCE, STACK_HZ_ENV

REPO_ROOT = Path(__file__).resolve().parents[2]
RSS_SAMPLE_S = 5.0
POLL_S = 0.5
SNAPSHOT_TIMEOUT_S = 30.0
ATTACH_MODES = ("once", "held", "none")
ATTACH_TIMEOUT_S = 60.0
KEPT_ENV = ("PATH", "LANG", "LC_ALL", "TERM")
EXAMPLES = """\
examples:
  .venv/bin/python -m scripts.gateway_idle_bench
  .venv/bin/python -m scripts.gateway_idle_bench --profiles 1 --runs 1 --window 30
  .venv/bin/python -m scripts.gateway_idle_bench --runs 1 --stacks --collapsed-out stacks.txt

Needs the repo's interpreter (psutil and the hermes imports). Everything runs in a temp directory
that is removed on exit; ~/.hermes is never read. Progress goes to stderr, one JSON line to stdout.
"""


def progress(message: str) -> None:
    print(f"[gateway-idle-bench] {message}", file=sys.stderr, flush=True)


def positive_int(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return value


def non_negative_int(text: str) -> int:
    value = int(text)
    if value < 0:
        raise argparse.ArgumentTypeError("must be 0 or more")
    return value


def positive_float(text: str) -> float:
    value = float(text)
    if value <= 0:
        raise argparse.ArgumentTypeError("must be positive")
    return value


def default_python() -> str:
    candidate = REPO_ROOT / ".venv" / "bin" / "python"
    return str(candidate) if candidate.exists() else sys.executable


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m scripts.gateway_idle_bench",
        description="Measure the idle CPU of a real `hermes gateway run` serving N seeded profiles.",
        epilog=EXAMPLES,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--profiles", type=positive_int, default=25, help="served profiles, default included (25)")
    parser.add_argument("--runs", type=positive_int, default=3, help="fresh gateway boots, median reported (3)")
    parser.add_argument("--warmup", type=positive_float, default=20.0, help="seconds after READY before measuring (20)")
    parser.add_argument("--window", type=positive_float, default=60.0, help="measured seconds per run (60)")
    parser.add_argument("--sessions", type=positive_int, default=40, help="sessions per profile (40)")
    parser.add_argument("--messages", type=positive_int, default=6, help="messages per session (6)")
    parser.add_argument("--meta-rows", type=non_negative_int, default=2000, help="state_meta rows per profile (2000)")
    parser.add_argument("--heavy-meta-rows", type=non_negative_int, default=7000,
                        help="state_meta rows in the default profile (7000)")
    parser.add_argument("--meta-value-bytes", type=positive_int, default=3000, help="bytes per state_meta value; under ~4000 keeps one row per page (3000)")
    parser.add_argument("--python", default=default_python(), help="interpreter that runs hermes (repo .venv)")
    parser.add_argument("--attach", choices=ATTACH_MODES, default="once",
                        help="real WebSocket client: once = attach then detach, held = stay attached, none (once)")
    parser.add_argument("--stacks", action="store_true", help="sample busy Python stacks inside the gateway")
    parser.add_argument("--stack-hz", type=positive_float, default=20.0, help="stack sampling rate with --stacks (20)")
    parser.add_argument("--collapsed-out", type=Path, help="write collapsed stacks (flamegraph input) of the median run")
    parser.add_argument("--ready-timeout", type=positive_float, default=240.0, help="seconds to wait for READY (240)")
    parser.add_argument("--stop-timeout", type=positive_float, default=45.0, help="seconds to wait for a clean stop (45)")
    parser.add_argument("--keep", action="store_true", help="keep the temp directory")
    return parser


@dataclass(frozen=True)
class Layout:
    root: Path
    home: Path
    hermes_home: Path
    work: Path
    hooks: Path
    snapshots: Path
    out_log: Path


def make_layout(root: Path, index: int) -> Layout:
    run_root = root / f"run-{index}"
    home = run_root / "home"
    layout = Layout(run_root, home, home / ".hermes", run_root / "work", run_root / "hooks",
                    run_root / "snapshots", run_root / "gateway.out")
    for path in (layout.hermes_home, layout.work, layout.hooks, layout.snapshots):
        path.mkdir(parents=True)
    (layout.hooks / "sitecustomize.py").write_text(SITECUSTOMIZE_SOURCE, encoding="utf-8")
    return layout


def scrubbed_env(layout: Layout) -> dict[str, str]:
    env = {key: os.environ[key] for key in KEPT_ENV if key in os.environ}
    env.update(
        HOME=str(layout.home),
        HERMES_HOME=str(layout.hermes_home),
        HERMES_DISABLE_LAZY_INSTALLS="1",
        PYTHONPATH=os.pathsep.join((str(layout.hooks), str(REPO_ROOT))),
        TMPDIR=str(layout.work),
    )
    return env


def unused_loopback_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def seed_profiles(args: argparse.Namespace, layout: Layout) -> dict:
    command = [
        args.python, "-m", "scripts.gateway_idle_bench.seed",
        "--hermes-home", str(layout.hermes_home), "--profiles", str(args.profiles),
        "--sessions", str(args.sessions), "--messages", str(args.messages),
        "--meta-rows", str(args.meta_rows), "--heavy-meta-rows", str(args.heavy_meta_rows),
        "--meta-value-bytes", str(args.meta_value_bytes), "--llm-port", str(unused_loopback_port()),
    ]
    env = scrubbed_env(layout)
    env["PYTHONPATH"] = str(REPO_ROOT)
    done = subprocess.run(command, env=env, cwd=layout.work, stdin=subprocess.DEVNULL, capture_output=True,
                          text=True, timeout=900, check=False)
    if done.returncode != 0:
        raise RuntimeError(f"seeding failed ({done.returncode}):\n{done.stderr[-2000:]}")
    return json.loads(done.stdout.strip().splitlines()[-1])


class Gateway:
    def __init__(self, args: argparse.Namespace, layout: Layout) -> None:
        self.layout = layout
        read_fd, self.control = os.pipe()
        env = scrubbed_env(layout)
        env.update({CONTROL_FD_ENV: str(read_fd), OUT_DIR_ENV: str(layout.snapshots),
                    STACK_HZ_ENV: str(args.stack_hz if args.stacks else 0)})
        out = layout.out_log.open("wb")
        try:
            self.process = subprocess.Popen(
                [args.python, str(REPO_ROOT / "hermes"), "gateway", "run"], env=env, cwd=layout.work,
                stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, pass_fds=(read_fd,),
                start_new_session=True)
        finally:
            out.close()
            os.close(read_fd)
        self.ps = psutil.Process(self.process.pid)

    def attach_command(self, args: argparse.Namespace, *flags: str) -> list[str]:
        return [args.python, "-m", "scripts.gateway_idle_bench.attach", *flags]

    def attach_env(self) -> dict[str, str]:
        env = scrubbed_env(self.layout)
        env["PYTHONPATH"] = str(REPO_ROOT)
        return env

    def attach_once(self, args: argparse.Namespace) -> None:
        done = subprocess.run(self.attach_command(args), env=self.attach_env(), cwd=self.layout.work,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              timeout=ATTACH_TIMEOUT_S, check=False)
        if done.returncode != 0:
            raise RuntimeError(f"client attach failed ({done.returncode}):\n{done.stderr[-1500:]}")

    def attach_held(self, args: argparse.Namespace) -> subprocess.Popen:
        return subprocess.Popen(self.attach_command(args, "--hold"), env=self.attach_env(), cwd=self.layout.work,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def alive(self) -> bool:
        return self.process.poll() is None

    def log_tail(self, lines: int = 25) -> str:
        return "\n".join(self.layout.out_log.read_text(encoding="utf-8-sig", errors="replace").splitlines()[-lines:])

    def wait_ready(self, expected_profiles: int, timeout: float) -> int:
        state_path = self.layout.hermes_home / "gateway_state.json"
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if not self.alive():
                raise RuntimeError(f"gateway exited {self.process.returncode} before READY:\n{self.log_tail()}")
            served = self.served_profiles(state_path)
            if served is not None and served >= (expected_profiles if expected_profiles > 1 else 0):
                return served
            time.sleep(POLL_S)
        raise RuntimeError(f"gateway not READY after {timeout:.0f}s:\n{self.log_tail()}")

    def served_profiles(self, state_path: Path) -> int | None:
        try:
            state = json.loads(state_path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return None
        if state.get("pid") != self.process.pid or state.get("gateway_state") != "running":
            return None
        return len(state.get("served_profiles") or [])

    def snapshot(self, name: str) -> dict:
        os.write(self.control, f"{name}\n".encode())
        target = self.layout.snapshots / f"{name}.json"
        deadline = time.monotonic() + SNAPSHOT_TIMEOUT_S
        while not target.exists():
            if time.monotonic() > deadline or not self.alive():
                raise RuntimeError(f"observer snapshot {name!r} never arrived:\n{self.log_tail()}")
            time.sleep(0.05)
        return json.loads(target.read_text(encoding="utf-8-sig"))

    def descendants(self) -> list[psutil.Process]:
        with contextlib.suppress(psutil.Error):
            return self.ps.children(recursive=True)
        return []

    def stop(self, timeout: float) -> None:
        with contextlib.suppress(OSError):
            os.close(self.control)
        family = [*self.descendants(), self.ps]
        with contextlib.suppress(psutil.Error):
            self.ps.terminate()
        try:
            self.process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            progress(f"gateway still running after {timeout:.0f}s, killing it")
        for proc in family:
            with contextlib.suppress(psutil.Error):
                proc.kill()
        psutil.wait_procs(family, timeout=10)


def cpu_seconds(proc: psutil.Process) -> float:
    times = proc.cpu_times()
    return times.user + times.system


def descendant_cpu(procs: Sequence[psutil.Process]) -> dict[int, float]:
    cpu = {}
    for proc in procs:
        with contextlib.suppress(psutil.Error):
            cpu[proc.pid] = cpu_seconds(proc)
    return cpu


def children_cpu_delta(before: dict[int, float], after: dict[int, float]) -> float:
    return sum(max(0.0, value - before.get(pid, 0.0)) for pid, value in after.items())


def rss_mb(procs: Sequence[psutil.Process]) -> float:
    total = 0
    for proc in procs:
        with contextlib.suppress(psutil.Error):
            total += proc.memory_info().rss
    return total / (1024 * 1024)


def log_levels(path: Path, start: int, end: int) -> tuple[int, int]:
    with path.open("rb") as handle:
        handle.seek(start)
        text = handle.read(max(0, end - start)).decode(errors="replace")
    return text.count(" WARNING "), text.count(" ERROR ")


def sleep_while_alive(gateway: Gateway, seconds: float, on_tick=None) -> None:
    deadline = time.monotonic() + seconds
    last_tick = 0.0
    while (remaining := deadline - time.monotonic()) > 0:
        if not gateway.alive():
            raise RuntimeError(f"gateway exited {gateway.process.returncode} while measuring:\n{gateway.log_tail()}")
        if on_tick is not None and time.monotonic() - last_tick >= RSS_SAMPLE_S:
            on_tick()
            last_tick = time.monotonic()
        time.sleep(min(POLL_S, remaining))


def measure_window(gateway: Gateway, window_s: float) -> tuple[report.WindowSample, dict, dict, float, float]:
    log_start = gateway.layout.out_log.stat().st_size
    load_start = os.getloadavg()[0]
    rss_samples: list[tuple[float, float]] = []

    def sample_rss() -> None:
        rss_samples.append((rss_mb([gateway.ps]), rss_mb(gateway.descendants())))

    start_snapshot = gateway.snapshot("start")
    cpu_before = cpu_seconds(gateway.ps)
    children_before = descendant_cpu(gateway.descendants())
    wall_before = time.monotonic()
    sleep_while_alive(gateway, window_s, sample_rss)
    end_snapshot = gateway.snapshot("end")
    wall = time.monotonic() - wall_before
    cpu = cpu_seconds(gateway.ps) - cpu_before
    children_cpu = children_cpu_delta(children_before, descendant_cpu(gateway.descendants()))
    sample_rss()
    warnings, errors = log_levels(gateway.layout.out_log, log_start, gateway.layout.out_log.stat().st_size)
    window = report.WindowSample(
        wall_s=wall, cpu_s=cpu, children_cpu_s=children_cpu,
        rss_mb=statistics.median(sample[0] for sample in rss_samples),
        children_rss_mb=statistics.median(sample[1] for sample in rss_samples),
        log_warnings=warnings, log_errors=errors)
    return window, start_snapshot, end_snapshot, load_start, os.getloadavg()[0]


def run_once(args: argparse.Namespace, root: Path, index: int) -> tuple[dict, list[str]]:
    layout = make_layout(root, index)
    progress(f"run {index + 1}/{args.runs}: seeding {args.profiles} profiles")
    seed_info = seed_profiles(args, layout)
    progress(f"run {index + 1}/{args.runs}: booting gateway ({seed_info})")
    gateway = Gateway(args, layout)
    held = None
    try:
        served = gateway.wait_ready(args.profiles, args.ready_timeout)
        progress(f"run {index + 1}/{args.runs}: READY, {served} profiles served, attach={args.attach}")
        if args.attach == "once":
            gateway.attach_once(args)
        elif args.attach == "held":
            held = gateway.attach_held(args)
        progress(f"run {index + 1}/{args.runs}: warming up {args.warmup:.0f}s")
        sleep_while_alive(gateway, args.warmup)
        progress(f"run {index + 1}/{args.runs}: measuring {args.window:.0f}s")
        window, start, end, load_start, load_end = measure_window(gateway, args.window)
    finally:
        if held is not None:
            held.kill()
            held.wait(timeout=10)
        gateway.stop(args.stop_timeout)
    result = report.RunResult(window, start, end, served, load_start, load_end,
                              {"meta_scan_ms_default": seed_info["meta_scan_ms_default"],
                               "meta_scan_ms_named": seed_info["meta_scan_ms_named"]})
    summary = report.run_summary(result, args.profiles, args.window)
    progress(f"run {index + 1}/{args.runs}: {summary['cpu_pct_one_core']}% of one core, rss {summary['rss_mb']} MB")
    return summary, report.collapsed_lines(start, end)


@contextlib.contextmanager
def interruptible() -> Iterator[None]:
    def raise_interrupt(signum, _frame):
        raise KeyboardInterrupt(f"signal {signum}")

    previous = signal.signal(signal.SIGTERM, raise_interrupt)
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, previous)


def run(args: argparse.Namespace, root: Path) -> dict:
    summaries, collapsed = [], []
    for index in range(args.runs):
        summary, lines = run_once(args, root, index)
        summaries.append(summary)
        collapsed.append(lines)
        shutil.rmtree(root / f"run-{index}", ignore_errors=True)
    result = report.aggregate(summaries)
    if args.collapsed_out and args.stacks:
        args.collapsed_out.write_text("\n".join(collapsed[result["detail_run"]]) + "\n", encoding="utf-8")
    return result


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = Path(tempfile.mkdtemp(prefix="gateway-idle-bench-"))
    try:
        with interruptible():
            print(json.dumps(run(args, root)), flush=True)
    except KeyboardInterrupt:
        progress("interrupted")
        return 130
    except RuntimeError as exc:
        progress(str(exc))
        return 1
    finally:
        if args.keep:
            progress(f"kept {root}")
        else:
            shutil.rmtree(root, ignore_errors=True)
    return 0
