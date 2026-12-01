"""The desk feed names the items another process changed, and an idle pass reads no desk store."""
import os

from gateway.desk import AskPayload, DeskItem, DeskStore, ItemKind, ItemState, Origin, Recipient
from tui_gateway.desk_feed import DeskFeed


def _item(item_id):
    target = Recipient("slack", "T0", "U0ALICE", "D0ALICE", None, True)
    return DeskItem(id=item_id, kind=ItemKind.ASK, state=ItemState.POSTING, revision=0,
                    origin=Origin("agent:default:slack:dm:D0OWNER", "default"), owner_id="U0OWNER",
                    platform="slack", scope_id="T0", payload=AskPayload("when?", target, None),
                    outcome=None, created_at=1_000.0, expires_at=2_000.0, settled_at=None, delivered_at=None)


def _age(home, seconds=60):
    for name in os.listdir(home):
        if name.startswith("desk.db"):
            path = home / name
            aged = os.stat(path).st_mtime_ns - seconds * 1_000_000_000
            os.utime(path, ns=(aged, aged))


def test_an_idle_pass_reads_no_desk_store_and_a_new_item_is_named(tmp_path, monkeypatch):
    quiet, busy = tmp_path / "quiet", tmp_path / "busy"
    quiet.mkdir()
    busy.mkdir()
    store = DeskStore(busy)
    store.reserve(_item("dk_first"))
    _age(busy)
    feed = DeskFeed()
    assert feed.changes([quiet, busy]) == []

    listings = []
    real_listing = DeskStore.listing
    monkeypatch.setattr(DeskStore, "listing", lambda self, *a, **k: listings.append(self) or real_listing(self, *a, **k))
    for _ in range(5):
        assert feed.changes([quiet, busy]) == []
    assert listings == []

    store.reserve(_item("dk_second"))
    _age(busy)
    moved = feed.changes([quiet, busy])

    assert [(home, item.id) for home, item in moved] == [(busy, "dk_second")]
    assert len(listings) == 1
