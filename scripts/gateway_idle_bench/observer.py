from __future__ import annotations

import collections
import ctypes
import json
import os
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

MAX_STACK_DEPTH = 40
THREAD_BASIC_INFO = 3
MACH_STATE_RUNNING = 1
LINUX_STATE_RUNNING = "R"
OBSERVER_THREAD_PREFIX = "bench-observer"

ThreadProbe = Callable[[threading.Thread], "tuple[float, bool] | None"]


class MachTimeValue(ctypes.Structure):
    _fields_ = [("seconds", ctypes.c_int), ("microseconds", ctypes.c_int)]


class MachThreadBasicInfo(ctypes.Structure):
    _fields_ = [
        ("user_time", MachTimeValue),
        ("system_time", MachTimeValue),
        ("cpu_usage", ctypes.c_int),
        ("policy", ctypes.c_int),
        ("run_state", ctypes.c_int),
        ("flags", ctypes.c_int),
        ("suspend_count", ctypes.c_int),
        ("sleep_time", ctypes.c_int),
    ]


def mach_probe() -> ThreadProbe:
    libc = ctypes.CDLL(None)
    libc.pthread_mach_thread_np.argtypes = [ctypes.c_void_p]
    libc.pthread_mach_thread_np.restype = ctypes.c_uint32
    libc.thread_info.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
    libc.thread_info.restype = ctypes.c_int
    count = ctypes.sizeof(MachThreadBasicInfo) // 4

    def probe(thread: threading.Thread) -> tuple[float, bool] | None:
        if thread.ident is None:
            return None
        info, size = MachThreadBasicInfo(), ctypes.c_uint32(count)
        port = libc.pthread_mach_thread_np(thread.ident)
        if libc.thread_info(port, THREAD_BASIC_INFO, ctypes.byref(info), ctypes.byref(size)) != 0:
            return None
        seconds = sum(t.seconds + t.microseconds / 1e6 for t in (info.user_time, info.system_time))
        return seconds, info.run_state == MACH_STATE_RUNNING

    return probe


def proc_probe() -> ThreadProbe:
    ticks = os.sysconf("SC_CLK_TCK")

    def probe(thread: threading.Thread) -> tuple[float, bool] | None:
        try:
            raw = Path(f"/proc/self/task/{thread.native_id}/stat").read_text(encoding="utf-8-sig")
        except OSError:
            return None
        fields = raw[raw.rindex(")") + 2:].split()
        return (int(fields[11]) + int(fields[12])) / ticks, fields[0] == LINUX_STATE_RUNNING

    return probe


def make_probe() -> ThreadProbe | None:
    if sys.platform == "darwin":
        return mach_probe()
    if sys.platform.startswith("linux"):
        return proc_probe()
    return None


def frame_label(frame, repo_root: str) -> str:
    code = frame.f_code
    path = code.co_filename
    if path.startswith(repo_root):
        return f"{path[len(repo_root) + 1:]}:{code.co_name}"
    return f"~{os.path.basename(path)}:{code.co_name}"


def collapse(frame, repo_root: str) -> str:
    labels = []
    leaf_line = f":{frame.f_lineno}"
    while frame is not None and len(labels) < MAX_STACK_DEPTH:
        labels.append(frame_label(frame, repo_root))
        frame = frame.f_back
    labels.reverse()
    return ";".join(labels) + leaf_line


class Observer:
    def __init__(self, control_fd: int, out_dir: Path, stack_hz: float, repo_root: str) -> None:
        self.control_fd = control_fd
        self.out_dir = out_dir
        self.interval = 1.0 / stack_hz if stack_hz > 0 else 0.0
        self.repo_root = repo_root
        self.probe = make_probe()
        self.stacks: collections.Counter[str] = collections.Counter()
        self.busy_by_thread: collections.Counter[str] = collections.Counter()
        self.samples_by_thread: collections.Counter[str] = collections.Counter()
        self.ticks = 0
        self.lock = threading.Lock()
        self.own_idents: set[int] = set()

    def start(self) -> None:
        self.spawn(self.serve_control, f"{OBSERVER_THREAD_PREFIX}-control")
        if self.interval > 0 and self.probe is not None:
            self.spawn(self.sample_loop, f"{OBSERVER_THREAD_PREFIX}-sampler")

    def spawn(self, target: Callable[[], None], name: str) -> None:
        thread = threading.Thread(target=target, name=name, daemon=True)
        thread.start()

    def sample_loop(self) -> None:
        self.own_idents.add(threading.get_ident())
        while True:
            time.sleep(self.interval)
            self.sample()

    def sample(self) -> None:
        frames = sys._current_frames()
        with self.lock:
            self.ticks += 1
            for thread in threading.enumerate():
                if thread.ident in self.own_idents or thread.ident not in frames:
                    continue
                state = self.probe(thread)
                if state is None:
                    continue
                self.samples_by_thread[thread.name] += 1
                if state[1]:
                    self.busy_by_thread[thread.name] += 1
                    self.stacks[f"{thread.name};{collapse(frames[thread.ident], self.repo_root)}"] += 1

    def thread_rows(self) -> list[dict]:
        rows = []
        for thread in threading.enumerate():
            state = self.probe(thread) if self.probe is not None else None
            if state is not None:
                rows.append({"name": thread.name, "native_id": thread.native_id, "cpu_s": state[0]})
        return rows

    def own_cpu_s(self) -> float:
        total = 0.0
        for thread in threading.enumerate():
            if thread.ident in self.own_idents and self.probe is not None:
                state = self.probe(thread)
                total += state[0] if state else 0.0
        return total

    def snapshot(self) -> dict:
        with self.lock:
            return {
                "monotonic": time.monotonic(),
                "threads": self.thread_rows(),
                "stacks": dict(self.stacks),
                "busy_by_thread": dict(self.busy_by_thread),
                "samples_by_thread": dict(self.samples_by_thread),
                "ticks": self.ticks,
                "observer_cpu_s": self.own_cpu_s(),
            }

    def serve_control(self) -> None:
        self.own_idents.add(threading.get_ident())
        pending = b""
        while True:
            chunk = os.read(self.control_fd, 256)
            if not chunk:
                return
            pending += chunk
            while b"\n" in pending:
                line, pending = pending.split(b"\n", 1)
                self.write_snapshot(line.decode().strip())

    def write_snapshot(self, name: str) -> None:
        target = self.out_dir / f"{name}.json"
        partial = target.with_suffix(".part")
        partial.write_text(json.dumps(self.snapshot()), encoding="utf-8")
        partial.replace(target)
