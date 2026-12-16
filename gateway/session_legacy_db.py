"""A legacy ``SessionDB`` view of a session authority's store, for Pal's fork-only gateway modules.

Upstream's storage-callers refactor replaced ``SessionAuthority.db`` (a ``SessionDB``) with ``persistence`` (the
storage interface). Pal modules that predate it still read ``authority.db``; this keeps them serving through the
SAME store holder the authority's persistence handle uses (one writer, one generation) until each is ported to the
interface. Upstream later removes ``SessionDB`` altogether: port every ``authority.db`` caller before syncing past it.
"""

from __future__ import annotations

import threading

from hermes_state import _SessionDB


class _SharedSessionDB(_SessionDB):
    def __init__(self, handle):
        self._target = None
        self._stack = None
        self._store = handle
        self.read_only = False
        self._lock = threading.Lock()
        self._calls = 0
        self._closed = False
        self._reference = None
        self._identity = None

    def close(self):
        return None

    def _holder(self):
        bound = self._store._bound_store() if hasattr(self._store, "_bound_store") else self._store
        return bound.holder()

    @property
    def db_path(self):
        return self._holder().db_path

    def _read_ctx(self, *args, **kwargs):
        return self._holder()._read_ctx(*args, **kwargs)

    def _execute_write(self, *args, **kwargs):
        return self._holder()._execute_write(*args, **kwargs)

    def _own_profile_name(self):
        from hermes_constants import profile_name_for_home

        return profile_name_for_home(self.db_path.parent)


def authority_session_db(authority):
    """The ``SessionDB`` view serving through *authority*'s own storage handle (shared, never closed here)."""
    from gateway.session_persistence import authority_persistence

    cached = getattr(authority, "_legacy_session_db", None)
    if cached is None:
        cached = authority._legacy_session_db = _SharedSessionDB(authority_persistence(authority))
    return cached
