from __future__ import annotations

import ctypes
import errno
import functools
import os
import stat
import struct
import sys
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

_ENTRIES_PER_PAUSE = 2000
_PAUSE_SECONDS = 0.002
_GONE = (errno.ENOENT, errno.ENOTDIR)


@dataclass(frozen=True, slots=True)
class Measurement:
    bytes: int = 0
    files: int = 0
    complete: bool = True

    def __add__(self, other: Measurement) -> Measurement:
        return Measurement(self.bytes + other.bytes, self.files + other.files, self.complete and other.complete)


def compaction_bytes(database: Path) -> int:
    return 2 * sum(path.stat().st_size for path in (database, database.with_name(f"{database.name}-wal")) if path.is_file())


def free_bytes(path: Path) -> int:
    if hasattr(os, "statvfs"):
        stats = os.statvfs(path)
        return stats.f_bavail * stats.f_frsize
    import shutil
    return shutil.disk_usage(path).free


def allocated(stats: os.stat_result) -> int:
    blocks = getattr(stats, "st_blocks", None)
    return stats.st_size if blocks is None else blocks * 512


class _AttrList(ctypes.Structure):
    _fields_ = [("bitmapcount", ctypes.c_ushort), ("reserved", ctypes.c_uint16), ("commonattr", ctypes.c_uint32),
                ("volattr", ctypes.c_uint32), ("dirattr", ctypes.c_uint32), ("fileattr", ctypes.c_uint32),
                ("forkattr", ctypes.c_uint32)]


_ATTR_BIT_MAP_COUNT = 5
_ATTR_CMNEXT_PRIVATESIZE = 0x8
_FSOPT_NOFOLLOW = 0x1
_FSOPT_ATTR_CMN_EXTENDED = 0x20


@functools.cache
def _getattrlist():
    if sys.platform != "darwin":
        return None
    function = ctypes.CDLL(None, use_errno=True).getattrlist
    function.argtypes = [ctypes.c_char_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_ulong]
    return function


def _private_bytes(path: str, stats: os.stat_result) -> int:
    if stats.st_nlink > 1 and stat.S_ISREG(stats.st_mode):
        return 0
    size = allocated(stats)
    call = _getattrlist()
    if call is None or not stat.S_ISREG(stats.st_mode) or not size:
        return size
    request = _AttrList(_ATTR_BIT_MAP_COUNT, 0, 0, 0, 0, 0, _ATTR_CMNEXT_PRIVATESIZE)
    reply = ctypes.create_string_buffer(32)
    if call(os.fsencode(path), ctypes.byref(request), reply, len(reply),
            _FSOPT_NOFOLLOW | _FSOPT_ATTR_CMN_EXTENDED) != 0:
        return size
    return min(size, struct.unpack_from("=Iq", reply.raw)[1])


def _walk(path: Path, exclude: frozenset[str], visit: Callable[[str, os.stat_result], None]) -> bool:
    complete = True
    try:
        top = os.lstat(path)
    except OSError as exc:
        return exc.errno in _GONE
    visit(str(path), top)
    if not stat.S_ISDIR(top.st_mode):
        return True
    pending, seen = [str(path)], 0
    while pending:
        current = pending.pop()
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    if entry.path in exclude:
                        continue
                    try:
                        stats = entry.stat(follow_symlinks=False)
                    except OSError as exc:
                        complete = complete and exc.errno in _GONE
                        continue
                    if stats.st_dev != top.st_dev:
                        continue
                    visit(entry.path, stats)
                    if stat.S_ISDIR(stats.st_mode):
                        pending.append(entry.path)
                    seen += 1
                    if seen % _ENTRIES_PER_PAUSE == 0:
                        time.sleep(_PAUSE_SECONDS)
        except OSError as exc:
            complete = complete and exc.errno in _GONE
    return complete


def measure(roots: Iterable[Path], exclude: frozenset[str] = frozenset(),
            seen_links: set[tuple[int, int]] | None = None) -> Measurement:
    links = seen_links if seen_links is not None else set()
    total = files = 0

    def visit(_path: str, stats: os.stat_result) -> None:
        nonlocal total, files
        if stats.st_nlink > 1 and stat.S_ISREG(stats.st_mode):
            key = (stats.st_dev, stats.st_ino)
            if key in links:
                return
            links.add(key)
        total += allocated(stats)
        files += 1

    complete = True
    for root in roots:
        complete = _walk(root, exclude, visit) and complete
    return Measurement(total, files, complete)


def reclaimable(path: Path) -> Measurement:
    total = files = 0

    def visit(name: str, stats: os.stat_result) -> None:
        nonlocal total, files
        total += _private_bytes(name, stats)
        files += 1

    complete = _walk(path, frozenset(), visit)
    return Measurement(total, files, complete)
