import argparse
import hashlib
import json
import os
import shlex
import subprocess
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import perf_backend
import perf_chat_open
import perf_common
import perf_delay_proxy
import perf_hitch
import perf_host
import perf_ios
import perf_report
import perf_sample
import perf_send
import perf_signpost
import perf_tour
from perf_common import IOS_DIR, PROFILE_SIZES, REPO

SCRIPTS = REPO / ".claude" / "skills" / "verify-ios" / "scripts"
PHASES = ("seed", "backend", "send", "host", "ios")
LAUNCH_TIMEOUT_SECONDS = 2400
CLEANUP_TIMEOUT_SECONDS = 600
IOS_TIMEOUT_SECONDS = 1800


def owner():
    return os.environ.get("VERIFY_IOS_OWNER", "pal-perf-baseline")


def state_root():
    if configured := os.environ.get("VERIFY_IOS_STATE_ROOT"):
        return Path(configured)
    digest = hashlib.sha1(str(REPO).encode(), usedforsecurity=False).hexdigest()[:12]
    return Path(f"/tmp/verify-ios-state-{os.getuid()}/{digest}")  # no-tmp: ok — verify-ios keeps its state here


def verify_ios(script, *args, timeout):
    env = {**os.environ, "VERIFY_IOS_OWNER": owner()}
    return subprocess.run([str(SCRIPTS / script), *args], env=env, capture_output=True, text=True, timeout=timeout, check=False)


def read_exports(path):
    values = {}
    for line in path.read_text().splitlines():
        if line.startswith("export "):
            key, _, value = line[len("export "):].partition("=")
            values[key] = shlex.split(value)[0] if value else ""
    return values


def git(*args):
    return subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True, check=False, timeout=30).stdout.strip()


def machine_load():
    return {
        "uptime": subprocess.run(["uptime"], capture_output=True, text=True, check=False, timeout=10).stdout.strip(),
        "booted_simulators": subprocess.run(["xcrun", "simctl", "list", "devices", "booted"], capture_output=True, text=True, check=False, timeout=60).stdout.count("(Booted)"),
    }


class Run:
    def __init__(self, args):
        self.args = args
        self.run_id = args.run_id or datetime.now().strftime("%Y%m%d-%H%M%S")
        self.out = IOS_DIR / "Artifacts" / "perf" / self.run_id
        self.out.mkdir(parents=True, exist_ok=False)
        self.results = {
            "run_id": self.run_id, "commit": git("rev-parse", "--short", "HEAD"), "dirty": bool(git("status", "--porcelain", "--", "apps/apple", "tui_gateway", "gateway", "hermes_state.py")),
            "load": {"before": machine_load()}, "errors": {}, "notes": [], "parameters": {
                "backend_rounds": args.backend_rounds, "send_rounds": args.send_rounds, "host_iterations": args.host_iterations,
                "ios_iterations": args.ios_iterations, "rtt_ms": args.rtt_ms, "profile_sizes": PROFILE_SIZES},
        }
        self.started_run = False
        self.target = {}
        self.proxy = None

    def phase(self, name, body):
        if name not in self.args.phases:
            self.results["notes"].append(f"phase {name} not selected")
            return None
        started = time.time()
        try:
            value = body()
        except Exception as error:  # health: allow BLE001 -- a failed phase is recorded and the run continues to the next phase
            self.results["errors"][name] = f"{type(error).__name__}: {error}"
            (self.out / f"{name}-error.txt").write_text(traceback.format_exc())
            return None
        self.results.setdefault("phase_seconds", {})[name] = round(time.time() - started, 1)
        return value

    def launch(self):
        if (state_root() / "run.env").exists():
            if not self.args.reuse_run:
                raise SystemExit("a verify-ios run is already active for this checkout; pass --reuse-run to measure it or run .claude/skills/verify-ios/scripts/cleanup first")
        else:
            completed = verify_ios("launch", timeout=LAUNCH_TIMEOUT_SECONDS)
            (self.out / "launch.log").write_text(completed.stdout + completed.stderr)
            if completed.returncode != 0:
                self.cleanup()
                raise SystemExit(f"verify-ios launch failed; see {self.out / 'launch.log'}")
            self.started_run = True
        self.target = read_exports(state_root() / "backend.env")
        os.environ.update(self.target)

    def delay_gateway(self):
        self.proxy = perf_delay_proxy.DelayProxy(self.target["HERMES_IOS_TEST_BASE_URL"], self.args.rtt_ms)
        self.proxy.__enter__()
        os.environ["HERMES_IOS_TEST_BASE_URL"] = self.proxy.url
        os.environ["VERIFY_IOS_BASE_URL"] = self.proxy.url
        self.results["gateway_url_for_clients"] = self.proxy.url

    def cleanup(self):
        completed = verify_ios("cleanup", timeout=CLEANUP_TIMEOUT_SECONDS)
        (self.out / "cleanup.log").write_text(completed.stdout + completed.stderr)
        self.results["cleanup_exit"] = completed.returncode
        return completed.returncode

    def seed(self):
        sizes = ",".join(f"{profile}={rows}" for profile, rows in PROFILE_SIZES.items())
        completed = subprocess.run(
            [sys.executable, "-I", str(perf_common.PERF_DIR / "perf_seed.py"), "--home", self.target["HERMES_IOS_E2E_HOME"], "--sizes", sizes],
            capture_output=True, text=True, check=False, cwd=REPO, timeout=LAUNCH_TIMEOUT_SECONDS)
        (self.out / "seed.log").write_text(completed.stdout + completed.stderr)
        if completed.returncode != 0:
            raise RuntimeError(f"seed failed: {completed.stderr[-400:]}")
        self.results["seed"] = {row["profile"]: row for row in json.loads(completed.stdout)}
        self.settle()

    def settle(self):
        time.sleep(perf_backend.REAP_SETTLE_SECONDS)

    def backend(self):
        fixtures = self.out / "fixtures"
        self.results["backend"] = perf_backend.run(self.args.backend_rounds, 3, fixtures)
        self.settle()

    def send(self):
        self.results["send"] = perf_send.run(self.args.send_rounds)
        self.settle()

    def host(self):
        fixtures = {
            f"{profile}-{rows}": (self.out / "fixtures" / f"resume-{profile}-{rows}.frame.json", self.out / "fixtures" / f"older-{profile}-{rows}.frame.json")
            for profile, rows in PROFILE_SIZES.items()}
        missing = [str(path) for pair in fixtures.values() for path in pair if not path.exists()]
        if missing:
            raise RuntimeError(f"no captured resume frames (run the backend phase first): {missing}")
        self.results["host"] = perf_host.run(fixtures, self.args.host_iterations, self.out)

    def ios(self):
        udid = next(line.split("=", 1)[1] for line in (state_root() / "run.env").read_text().splitlines() if line.startswith("UDID="))
        stream_path = self.out / "os-log-stream.txt"
        with perf_ios.LogStream(udid, stream_path), perf_ios.RssSampler(udid) as sampler:
            evidence, output = perf_ios.drive(self.args.ios_iterations, owner(), dict(os.environ), IOS_TIMEOUT_SECONDS, "perf-baseline")
        (self.out / "drive.log").write_text(output)
        if evidence is None:
            raise RuntimeError("drive produced no evidence")
        self.results["ios_evidence"] = str(evidence)
        verdict = (evidence / "verdict.txt").read_text().strip() if (evidence / "verdict.txt").exists() else "no verdict"
        self.results["ios_verdict"] = verdict
        analysis = perf_ios.analyze(evidence, sampler.samples, [stream_path, evidence / "app-os-log.txt"])
        (self.out / "ios-opens.json").write_text(json.dumps(analysis["opens"], indent=1))
        (self.out / "ios-rss-samples.json").write_text(json.dumps(sampler.samples))
        self.results["ios"] = {key: analysis[key] for key in ("open_summary", "launch_summary", "errors")}
        if not verdict.startswith("verdict=PASS"):
            raise RuntimeError(f"drive verdict: {verdict}")
        if analysis["errors"]:
            raise RuntimeError(f"{len(analysis['errors'])} opens could not be matched to app marks: {analysis['errors'][:3]}")

    def execute(self):
        needs_backend = any(name in self.args.phases for name in ("seed", "backend", "send", "ios"))
        try:
            if needs_backend:
                self.launch()
                if self.args.rtt_ms:
                    self.delay_gateway()
            self.phase("seed", self.seed)
            self.phase("backend", self.backend)
            self.phase("send", self.send)
            self.phase("host", self.host)
            self.phase("ios", self.ios)
        finally:
            if self.proxy:
                self.proxy.__exit__()
            if self.started_run and not self.args.keep_run:
                self.cleanup()
            self.results["load"]["after"] = machine_load()
            if self.args.rtt_ms:
                self.results["notes"].append(
                    f"All gateway traffic of the Python phases and the simulator app crossed a local TCP proxy adding {self.args.rtt_ms} ms round trip ({self.args.rtt_ms / 2:g} ms each way per chunk, no loss, no bandwidth cap); the stub LLM and the host phase are not delayed.")
            self.results["notes"] += [
                "Mac app end to end skipped: the Mac UI tests sign in through the real login Keychain, so a run would overwrite the owner's saved Pal credentials; the host PalKit stage stands in for the shared Mac code path.",
                "iOS numbers come from the Debug build verify-ios builds (unoptimised app modules); host stages run a release and a debug build of PalKit for comparison.",
                f"Cold gateway means no live session for the chat (the gateway drops a chat {perf_backend.REAP_SETTLE_SECONDS}s after its last viewer leaves); cold cache means the app's chat cache file was deleted.",
                "Main-thread hangs are not captured: the simulator has no hang reporter and no instruments trace was taken.",
            ]
            (self.out / "results.json").write_text(json.dumps(self.results, indent=1, default=str))
            text = perf_report.render(self.results)
            (self.out / "results.txt").write_text(text)
        print(text)
        print(f"artifacts: {self.out}")
        return 1 if self.results["errors"] else 0


def main():
    parser = argparse.ArgumentParser(description="Pal chat-open performance baseline: seed long Bot Chats, measure backend, host and iOS simulator")
    commands = parser.add_subparsers(dest="command")
    run = commands.add_parser("run", help="measure (default)")
    run.add_argument("--run-id")
    run.add_argument("--phases", default=",".join(PHASES))
    run.add_argument("--backend-rounds", type=int, default=6)
    run.add_argument("--send-rounds", type=int, default=5)
    run.add_argument("--rtt-ms", type=int, default=0, help="delay every chunk between the clients (Python phases and the simulator app) and the sandbox gateway by half of this each way")
    run.add_argument("--host-iterations", type=int, default=15)
    run.add_argument("--ios-iterations", type=int, default=5)
    run.add_argument("--reuse-run", action="store_true", help="measure the verify-ios run already active for this checkout and leave it up")
    run.add_argument("--keep-run", action="store_true", help="do not run verify-ios cleanup afterwards")
    compare = commands.add_parser("compare", help="print metric deltas between two results.json files")
    compare.add_argument("before")
    compare.add_argument("after")
    hitch = commands.add_parser("hitch", help="summarize one hitch report, or compare two (JSON file or captured stdout holding a PAL_HITCH line)")
    hitch.add_argument("report")
    hitch.add_argument("after", nargs="?")
    signposts = commands.add_parser("signposts", help="list the Connect Apps signposts from xctrace exports (the os-signpost-interval and os-signpost tables): n, p50, p95, max, total, whole run and the Connect Apps step window")
    signposts.add_argument("exports", nargs="+", help="xctrace export XML files (one per table)")
    signposts.add_argument("--offset", type=float, default=0.0, help="seconds between the recording start and step 1 (default %(default)s)")
    chat_open = commands.add_parser("chatopen", help="summarize pal-chat-open.jsonl traces (PAL_PERF=1 app runs): step timings, time to the cached and newest frame, stale caches, slow opens with no syncing state")
    chat_open.add_argument("paths", nargs="*", help="pal-chat-open.jsonl files or directories holding one (default $PAL_PERF_DIR)")
    chat_open.add_argument("--json", action="store_true", help="print the summary as JSON")
    tour = commands.add_parser("tour", help="print the per-surface frame-pacing table of a perf-mac-tour directory (a run-N directory or the directory holding several), or the before/after comparison of two")
    tour.add_argument("dir")
    tour.add_argument("after", nargs="?")
    samples = commands.add_parser("samples", help="main-thread hot paths per tour surface from a run recorded with perf-mac-tour --trace sample")
    samples.add_argument("run_dir")
    samples.add_argument("--surface", action="append", help="limit to this surface (repeatable)")
    samples.add_argument("--top", type=int, default=12)
    arguments = sys.argv[1:]
    if not arguments or arguments[0].startswith("-"):
        arguments = ["run", *arguments]
    args = parser.parse_args(arguments)
    if args.command == "compare":
        print(perf_report.compare(args.before, args.after))
        return 0
    if args.command == "hitch":
        try:
            print(perf_hitch.render(args.report, args.after), end="")
        except perf_hitch.HitchReportError as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
        return 0
    if args.command == "chatopen":
        try:
            print(perf_chat_open.render(args.paths, args.json), end="")
        except perf_chat_open.ChatOpenError as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
        return 0
    if args.command == "tour":
        try:
            print(perf_tour.render(args.dir, args.after), end="")
        except perf_tour.TourError as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
        return 0
    if args.command == "samples":
        try:
            print(perf_sample.render(args.run_dir, args.surface, args.top), end="")
        except (perf_sample.SampleError, perf_tour.TourError) as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
        return 0
    if args.command == "signposts":
        try:
            print(perf_signpost.render(args.exports, args.offset), end="")
        except perf_signpost.SignpostError as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
        return 0
    if args.rtt_ms < 0:
        parser.error("--rtt-ms must not be negative")
    args.phases = [name for name in args.phases.split(",") if name]
    unknown = set(args.phases) - set(PHASES)
    if unknown:
        parser.error(f"unknown phases {sorted(unknown)}; choose from {PHASES}")
    return Run(args).execute()


if __name__ == "__main__":
    sys.exit(main())
