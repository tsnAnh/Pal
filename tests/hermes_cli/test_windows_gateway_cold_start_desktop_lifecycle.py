"""#76129: a live Desktop-supervised backend in the spawn ledger owns the gateway lifecycle;
an orphaned one does not.
"""

from __future__ import annotations


from hermes_cli import process_identity
from hermes_cli import update_cmd


def _live_serve_ledger_entry() -> dict:
    return {
        "pid": 111,
        "create_time": 1.0,
        "purpose": "serve",
        "install": "abc",
        "spawner_pid": 99,
        "spawner_create": 0.5,
    }

def test_ledger_live_serve_with_live_spawner_owns_lifecycle(monkeypatch):
    monkeypatch.setattr(
        process_identity, "ledger_entries", lambda **_k: [_live_serve_ledger_entry()]
    )
    monkeypatch.setattr(process_identity, "spawner_is_dead", lambda _e: False)

    assert update_cmd._desktop_owns_gateway_lifecycle() is True

def test_orphaned_control_plane_does_not_own_lifecycle(monkeypatch):
    monkeypatch.setattr(
        process_identity, "ledger_entries", lambda **_k: [_live_serve_ledger_entry()]
    )
    monkeypatch.setattr(process_identity, "spawner_is_dead", lambda _e: True)

    assert update_cmd._desktop_owns_gateway_lifecycle() is False
