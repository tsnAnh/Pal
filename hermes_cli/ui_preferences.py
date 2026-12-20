"""Machine-level UI preferences store location and its directory lock (#145213).

One JSON document per machine, beside the ROOT Hermes home (``get_default_hermes_root()``, never a
profile's ``HERMES_HOME``). Native Desktop writes it; the saved gateway connections and Cloud
accounts share its ``<store>.lock`` directory lock (``mkdir`` is atomic on every OS and in Node), so
their writers never interleave with a Desktop write.
"""

from __future__ import annotations

import os
import secrets
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Iterator, Optional


STORE_NAME = "ui-preferences.json"
_LOCK_WAIT_S = 3.0
_LOCK_STALE_S = 10.0
_LOCK_POLL_S = 0.02
_thread_lock = threading.Lock()


class PreferencesBusy(RuntimeError):
    """Another writer held the store lock past the wait."""


def store_path(root: Optional[Path] = None) -> Path:
    """The machine's preferences file, resolved by the same rule native Desktop applies to its
    ``HERMES_HOME`` (``resolveDesktopHermesHome`` + ``uiPreferencesRoot``): a profile home
    (``<root>/profiles/<name>``, judged on the path as given, so a symlinked profile directory
    still names its root) names its root, any other home is its own root, and that root is then
    resolved through symlinks on both sides. Every profile one process serves maps to the same
    root, so this read is profile-independent by design (not a launch-profile leak)."""
    if root is None:
        from hermes_constants import get_hermes_home

        home = Path(os.path.abspath(get_hermes_home()))
        root = (home.parent.parent if home.parent.name.lower() == "profiles" else home).resolve()
    return Path(root) / STORE_NAME


def _owner_file(lock_dir: Path) -> Path:
    return lock_dir / "owner"


def _release(lock_dir: Path, token: str) -> None:
    """Remove the lock only while it is still ours: a lock broken as stale and re-taken by another
    writer must not be removed by the writer that lost it."""
    if not _owns(lock_dir, token):
        return
    try:
        _owner_file(lock_dir).unlink()
        os.rmdir(lock_dir)
    except OSError:
        pass


def _owns(lock_dir: Path, token: str) -> bool:
    try:
        return _owner_file(lock_dir).read_text(encoding="utf-8-sig") == token
    except OSError:
        return False


def _break_if_stale(lock_dir: Path) -> None:
    try:
        stale = time.time() - lock_dir.stat().st_mtime > _LOCK_STALE_S
    except FileNotFoundError:
        return
    if not stale:
        return
    # A writer that died holding the lock must not wedge every later write. Writes hold it for
    # milliseconds, and the data file itself is only ever replaced whole.
    try:
        _owner_file(lock_dir).unlink(missing_ok=True)
        os.rmdir(lock_dir)
    except OSError:
        pass


@contextmanager
def _store_lock(path: Path) -> Iterator[Callable[[], bool]]:
    """Cross-process lock shared with the Electron writer: the ``<store>.lock`` directory, whose
    ``owner`` file names the holder."""
    lock_dir = path.with_name(path.name + ".lock")
    token = f"{os.getpid()}-{secrets.token_hex(8)}"
    deadline = time.monotonic() + _LOCK_WAIT_S
    with _thread_lock:
        while True:
            try:
                os.mkdir(lock_dir)
                break
            except FileExistsError:
                _break_if_stale(lock_dir)
                if time.monotonic() > deadline:
                    raise PreferencesBusy("preferences store is busy")
                time.sleep(_LOCK_POLL_S)
        try:
            _owner_file(lock_dir).write_text(token, encoding="utf-8")
            yield lambda: _owns(lock_dir, token)
        finally:
            _release(lock_dir, token)


