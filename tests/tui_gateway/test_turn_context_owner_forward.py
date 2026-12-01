from persistence_assembly import open_persistence, profile_scope
from tui_gateway import server

from tests.fixtures.storage_seed import seed_session

from tests.tui_gateway.test_legacy_submit_forwards_to_owner import _legacy, _owner

NOTE = '[@mentions resolved from the Bot Mode roster: @faker-kit = agent profile "faker-kit"]'


def test_the_forwarded_admission_commits_the_note_beside_the_untouched_typed_text(monkeypatch, tmp_path):
    db = open_persistence(profile_scope(home=tmp_path))
    sid, key, turns, _emitted = _legacy(monkeypatch, db)
    try:
        seed_session(db, key, "test")
        epoch = db.runtime.begin_epoch(instance_id="gateway")
        db.admissions.admit(epoch=epoch, principal_id="bot", session_id=key, request_id="dm-1",
                            payload={"text": "a message_agent DM"})
        db.admissions.claim(epoch=epoch, session_id=key)
        _owner(monkeypatch, db, key, epoch)

        reply = server.handle_request({"id": "p", "method": "prompt.submit", "params": {
            "session_id": sid, "text": "ask @faker-kit to say hi", "turn_context": f"  {NOTE}\n"}})

        assert reply["result"]["status"] == "queued" and reply["result"]["forwarded"] is True, reply
        assert turns == []
        mine = next(r for r in db.admissions.list(session_id=key) if r.principal_id != "bot")
        assert mine.payload["text"] == "ask @faker-kit to say hi"
        assert mine.payload["cli_turn_v1"] == {"turn_context": NOTE}
    finally:
        db.close()
