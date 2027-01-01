from __future__ import annotations

import ctypes
import functools
import os
import struct
import sys
from dataclasses import dataclass
from pathlib import Path

_SYSTEM_PREFIXES = ("/System/", "/usr/libexec/", "/usr/bin/", "/usr/sbin/", "/sbin/", "/bin/")
_XCODE_HELPER = "/Contents/SharedFrameworks/DVTInstrumentsFoundation.framework/"
_RUSAGE_INFO_V2 = 2
_DISK_WRITTEN_OFFSET = 16 + 8 * 17


@dataclass(frozen=True, slots=True)
class Holders:
    paths: frozenset[str]
    complete: bool

    def blocks(self, path: Path) -> str | None:
        if not self.complete:
            return "could not check whether it is in use"
        target = os.path.realpath(path)
        prefix = target + os.sep
        if any(held == target or held.startswith(prefix) for held in self.paths):
            return "in use right now"
        return None


def _may_be_ignored(process) -> bool:
    import psutil

    try:
        exe = process.exe()
    except (psutil.NoSuchProcess, psutil.ZombieProcess):
        return True
    except (psutil.Error, OSError):
        return False
    return exe.startswith(_SYSTEM_PREFIXES) or _XCODE_HELPER in exe


def _held_by(process) -> tuple[set[str], bool]:
    import psutil

    held: set[str] = set()
    readable = True
    for read in (lambda: [row.path for row in process.open_files()], lambda: [process.cwd()]):
        try:
            held.update(path for path in read() if path)
        except (psutil.NoSuchProcess, psutil.ZombieProcess):
            return set(), True
        except (psutil.Error, OSError, RuntimeError):
            readable = False
    try:
        held.add(process.exe())
    except (psutil.Error, OSError):
        pass
    return {path for path in held if path}, readable or _may_be_ignored(process)


def current_holders() -> Holders:
    import psutil

    held: set[str] = set()
    complete = True
    uid = os.getuid() if hasattr(os, "getuid") else None
    for process in psutil.process_iter(["pid"]):
        try:
            if uid is not None and process.uids().real != uid:
                continue
        except (psutil.NoSuchProcess, psutil.ZombieProcess):
            continue
        except (psutil.Error, OSError):
            complete = complete and _may_be_ignored(process)
            continue
        paths, known = _held_by(process)
        held |= paths
        complete = complete and known
    return Holders(frozenset(held), complete)


@functools.cache
def _libproc():
    return ctypes.CDLL("/usr/lib/libproc.dylib")


def _bytes_written(process) -> int:
    if sys.platform == "darwin":
        reply = ctypes.create_string_buffer(512)
        if _libproc().proc_pid_rusage(process.pid, _RUSAGE_INFO_V2, reply) != 0:
            return 0
        return struct.unpack_from("=Q", reply.raw, _DISK_WRITTEN_OFFSET)[0]
    counters = getattr(process, "io_counters", None)
    return counters().write_bytes if counters is not None else 0


def tree_bytes_written(pid: int) -> int:
    import psutil

    try:
        root = psutil.Process(pid)
        processes = [root, *root.children(recursive=True)]
    except (psutil.Error, OSError):
        return 0
    total = 0
    for process in processes:
        try:
            total += _bytes_written(process)
        except (psutil.Error, OSError):
            continue
    return total
