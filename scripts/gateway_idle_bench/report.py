from __future__ import annotations

import collections
import re
import statistics
from dataclasses import dataclass, field

OBSERVER_PREFIX = "bench-observer"
TOP = 10
DIGITS = re.compile(r"\d+")
LINE_SUFFIX = re.compile(r":\d+$")


@dataclass(frozen=True)
class WindowSample:
    wall_s: float
    cpu_s: float
    children_cpu_s: float
    rss_mb: float
    children_rss_mb: float
    log_warnings: int
    log_errors: int


@dataclass
class RunResult:
    window: WindowSample
    start_snapshot: dict
    end_snapshot: dict
    served_profiles: int
    load_avg_start: float
    load_avg_end: float
    extra: dict = field(default_factory=dict)


def thread_group(name: str) -> str:
    return DIGITS.sub("N", name)


def thread_cpu_deltas(start: dict, end: dict) -> dict[str, float]:
    before = {row["native_id"]: row["cpu_s"] for row in start["threads"]}
    deltas: collections.Counter[str] = collections.Counter()
    for row in end["threads"]:
        if row["name"].startswith(OBSERVER_PREFIX):
            continue
        deltas[thread_group(row["name"])] += max(0.0, row["cpu_s"] - before.get(row["native_id"], 0.0))
    return dict(deltas)


def per_thread_top(start: dict, end: dict, wall_s: float, total_cpu_s: float) -> dict:
    deltas = thread_cpu_deltas(start, end)
    ranked = sorted(deltas.items(), key=lambda item: item[1], reverse=True)
    attributed = sum(deltas.values())
    return {
        "top": [{"thread": name, "cpu_pct_one_core": round(cpu / wall_s * 100, 3),
                 "share_of_process": round(cpu / total_cpu_s, 4) if total_cpu_s else 0.0}
                for name, cpu in ranked[:TOP]],
        "attributed_cpu_s": round(attributed, 3),
        "unattributed_cpu_s": round(total_cpu_s - attributed, 3),
    }


def thread_groups_present(snapshot: dict) -> dict[str, int]:
    names = (thread_group(row["name"]) for row in snapshot["threads"] if not row["name"].startswith(OBSERVER_PREFIX))
    return dict(sorted(collections.Counter(names).items()))


def counter_delta(start: dict, end: dict) -> collections.Counter:
    delta: collections.Counter = collections.Counter(end)
    delta.subtract(start)
    return +delta


def stack_hotspot(key: str) -> str:
    frames = key.split(";")[1:]
    frames[-1] = LINE_SUFFIX.sub("", frames[-1])
    repo_frames = [frame for frame in frames if not frame.startswith("~")]
    return (repo_frames or frames)[-1]


def share_table(counts: collections.Counter, total: int) -> list[dict]:
    return [{"name": name, "share": round(count / total, 4)} for name, count in counts.most_common(TOP)]


def stack_shares(start: dict, end: dict) -> dict | None:
    stacks = counter_delta(start["stacks"], end["stacks"])
    total = sum(stacks.values())
    if total == 0:
        return None
    by_thread: collections.Counter[str] = collections.Counter()
    by_hotspot: collections.Counter[str] = collections.Counter()
    for key, count in stacks.items():
        by_thread[thread_group(key.split(";", 1)[0])] += count
        by_hotspot[f"{thread_group(key.split(';', 1)[0])} > {stack_hotspot(key)}"] += count
    return {
        "busy_samples": total,
        "ticks": end["ticks"] - start["ticks"],
                "by_thread": share_table(by_thread, total),
        "by_hotspot": share_table(by_hotspot, total),
    }


def collapsed_lines(start: dict, end: dict) -> list[str]:
    stacks = counter_delta(start["stacks"], end["stacks"])
    return [f"{key} {count}" for key, count in sorted(stacks.items())]


def run_summary(run: RunResult, profiles: int, configured_window_s: float) -> dict:
    window = run.window
    total_cpu = window.cpu_s
    shares = stack_shares(run.start_snapshot, run.end_snapshot)
    observer_cpu = run.end_snapshot["observer_cpu_s"] - run.start_snapshot["observer_cpu_s"]
    return {
        "profiles": profiles,
        "profiles_served": run.served_profiles,
        "window_s": configured_window_s,
        "window_actual_s": round(window.wall_s, 2),
        "cpu_s": round(total_cpu, 3),
        "cpu_pct_one_core": round(total_cpu / window.wall_s * 100, 3),
        "observer_cpu_s": round(observer_cpu, 3),
        "cpu_pct_one_core_excluding_observer": round((total_cpu - observer_cpu) / window.wall_s * 100, 3),
        "children_cpu_pct_one_core": round(window.children_cpu_s / window.wall_s * 100, 3),
        "rss_mb": round(window.rss_mb, 1),
        "children_rss_mb": round(window.children_rss_mb, 1),
        "per_thread": per_thread_top(run.start_snapshot, run.end_snapshot, window.wall_s, total_cpu),
        "stack_shares": shares,
        "thread_groups": thread_groups_present(run.end_snapshot),
        "log_warnings_in_window": window.log_warnings,
        "log_errors_in_window": window.log_errors,
        "load_avg_1m": [round(run.load_avg_start, 2), round(run.load_avg_end, 2)],
        **run.extra,
    }


def spread(values: list[float]) -> dict:
    return {"median": round(statistics.median(values), 3), "min": round(min(values), 3), "max": round(max(values), 3)}


def aggregate(summaries: list[dict]) -> dict:
    cpu = [item["cpu_pct_one_core"] for item in summaries]
    median_cpu = statistics.median_low(cpu)
    detail = min(summaries, key=lambda item: abs(item["cpu_pct_one_core"] - median_cpu))
    return {
        "profiles": summaries[0]["profiles"],
        "profiles_served": summaries[0]["profiles_served"],
        "window_s": summaries[0]["window_s"],
        "runs": len(summaries),
        "cpu_pct_one_core": spread(cpu),
        "rss_mb": spread([item["rss_mb"] for item in summaries]),
        "per_run_cpu_pct_one_core": cpu,
        "detail_run": summaries.index(detail),
        "per_thread": detail["per_thread"]["top"],
        "unattributed_cpu_s": detail["per_thread"]["unattributed_cpu_s"],
        "observer_cpu_s": detail["observer_cpu_s"],
        "cpu_pct_one_core_excluding_observer": detail["cpu_pct_one_core_excluding_observer"],
        "stack_shares": detail["stack_shares"],
        "children_cpu_pct_one_core": detail["children_cpu_pct_one_core"],
        "thread_groups": detail["thread_groups"],
        "log_warnings_in_window": detail["log_warnings_in_window"],
        "log_errors_in_window": detail["log_errors_in_window"],
        "load_avg_1m": detail["load_avg_1m"],
        **{key: detail[key] for key in detail if key.startswith("meta_scan_ms")},
    }
