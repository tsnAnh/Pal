"""The SQL view of a session authority's store, for Pal's fork-only gateway modules that run their own statements.

It serves through the SAME store holder the authority's persistence handle uses (one writer, one generation). Verbs
beyond the lineage lookups below live on ``authority.persistence``; this carries the connection access they lack.
"""

from __future__ import annotations


class _SharedSessionDB:
    def __init__(self, handle):
        self._store = handle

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

    def get_session_by_title(self, title):
        record = self._store.sessions.get_by_title(title)
        return None if record is None else record.as_session_row()

    def get_compression_tip(self, session_id):
        return str(self._store.lineage.tip(session_id))

    def get_compression_lineage(self, session_id):
        return [str(member) for member in self._store.lineage.lineage(session_id)]


def authority_session_db(authority):
    """The SQL view serving through *authority*'s own storage handle (shared, never closed here)."""
    from gateway.session_persistence import authority_persistence

    cached = getattr(authority, "_legacy_session_db", None)
    if cached is None:
        cached = authority._legacy_session_db = _SharedSessionDB(authority_persistence(authority))
    return cached
