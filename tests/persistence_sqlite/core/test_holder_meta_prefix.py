"""The store holder's ``state_meta`` prefix read: empty prefix reads nothing, the key index serves every other."""
import pytest

from persistence_assembly import open_persistence, profile_scope
from tests.fixtures.storage_holder import raw_holder

_MAX = chr(0x10FFFF)


def test_empty_prefix(tmp_path):
    with open_persistence(profile_scope(home=tmp_path)) as store:
        store.state_meta.set("loop:s1", "1")
        assert raw_holder(store).list_meta_prefix("") == []


def test_prefix_read_is_served_by_the_key_index_not_a_table_scan(tmp_path):
    with open_persistence(profile_scope(home=tmp_path)) as store:
        for index in range(200):
            store.state_meta.set(f"gateway.admission.result:{index}", "x")
        holder = raw_holder(store)
        statements: list[str] = []
        with holder._read_ctx() as conn:
            conn.set_trace_callback(statements.append)
        holder.list_meta_prefix("loop:")
        with holder._read_ctx() as conn:
            conn.set_trace_callback(None)
            select = next(sql for sql in statements if "state_meta" in sql)
            plan = [row[3] for row in conn.execute(f"EXPLAIN QUERY PLAN {select}")]
    assert any(detail.startswith("SEARCH state_meta USING") for detail in plan), plan
    assert not any(detail.startswith("SCAN") for detail in plan), plan


@pytest.mark.parametrize("prefix", [
    "loop:", "Loop:", "heartbeat:", "a", "gateway.admission.", "50%", "a_", "é", "~", "\x7f", "z", _MAX, "a" + _MAX, _MAX + _MAX,
    "\ud7ff",
])
def test_prefix_read_returns_exactly_the_literal_prefix_rows_in_stored_order(tmp_path, prefix):
    keys = [
        "loop:b", "LOOP:x", "Loop:s", "loop:a", "loopy", "heartbeat:1", "a", "a_b", "axb", "50%", "500", "é1", "É1",
        "~tilde", "\x7fdel", "z", "zz", _MAX, "a" + _MAX, "a" + _MAX + "q", _MAX + _MAX + "r", "\ud7ffx", "y",
        "gateway.admission.result:1", "gateway.admission.resulu", "gateway.admission", "gateway.admissioo",
    ]
    with open_persistence(profile_scope(home=tmp_path)) as store:
        for key in keys:
            store.state_meta.set(key, key.upper())
        store.state_meta.set(keys[0], "again")
        expected = [(key, "again" if key == keys[0] else key.upper()) for key in keys if key.startswith(prefix)]
        assert raw_holder(store).list_meta_prefix(prefix) == expected
