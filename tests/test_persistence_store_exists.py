"""An existence check polled by idle gates never opens the database it asks about."""
import sqlite3

import pytest

from persistence_assembly import profile_scope, store_exists


@pytest.fixture
def opened(monkeypatch):
    real = sqlite3.connect
    paths = []

    def counting(database, *args, **kwargs):
        paths.append(str(database))
        return real(database, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", counting)
    return paths


def test_a_home_without_a_store_has_none(tmp_path, opened):
    assert store_exists(profile_scope(home=tmp_path)) is False
    assert opened == []


def test_a_store_is_found_without_opening_it(tmp_path, opened):
    with sqlite3.connect(tmp_path / "state.db") as conn:
        conn.execute("CREATE TABLE sessions (id TEXT)")
    opened.clear()

    assert store_exists(profile_scope(home=tmp_path)) is True
    assert opened == []


def test_an_unreadable_store_still_exists(tmp_path, opened):
    (tmp_path / "state.db").write_bytes(b"not a database" * 100)

    assert store_exists(profile_scope(home=tmp_path)) is True
    assert opened == []
