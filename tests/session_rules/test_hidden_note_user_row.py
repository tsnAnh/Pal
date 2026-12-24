import pytest

from agent.message_metadata import authored_user_text
from agent.user_turn_text import typed_user_texts
from session_rules.turns import (
    _merge_consecutive_users,
    history_before_user_originated_turn,
    project_compaction_message_for_display,
)
from session_rules.welded_notes import with_welded_notes_resolved

NOTE = "Note from the planner bot: slot 4 is free."
ASK = "please book slot 4"
MORE = "and tell me when it is done"


def _note(uid="uid-note", row_id=1, timestamp=100.0, kind="internal_notification"):
    return {"role": "user", "content": NOTE, "display_kind": kind, "message_uid": uid, "_row_id": row_id,
            "timestamp": timestamp}


def _plain(text=ASK, uid="uid-ask", row_id=2, timestamp=200.0):
    return {"role": "user", "content": text, "message_uid": uid, "_row_id": row_id, "timestamp": timestamp}


def _merge(*rows):
    merged, repairs = _merge_consecutive_users([dict(row) for row in rows])
    assert len(merged) == 1 and repairs == len(rows) - 1
    return merged[0]


def _shown(row):
    return project_compaction_message_for_display(row)["content"]


def test_hidden_note_then_plain_shows_only_the_ask_at_the_ask_time():
    row = _merge(_note(), _plain())
    assert row["content"] == f"{NOTE}\n\n{ASK}"
    assert _shown(row) == ASK
    assert authored_user_text(row, row["content"]) == ASK
    assert row["message_uid"] == "uid-ask"
    assert row["timestamp"] == 200.0
    assert row["_row_id"] == 2
    assert "display_kind" not in row
    assert row["_absorbed_message_uids"] == ["uid-note"]


def test_the_ask_alone_is_what_rewind_and_edit_offer():
    row = _merge(_note(), _plain())
    prefix, view = history_before_user_originated_turn([row], 0)
    assert view["content"] == ASK
    assert prefix == []


def test_the_note_is_not_the_owner_words_after_compaction():
    row = _merge(_note(), _plain())
    assert list(typed_user_texts([row])) == [ASK]


def test_plain_then_hidden_note_shows_only_the_ask_and_keeps_its_identity():
    row = _merge(_plain(), _note(uid="uid-note", row_id=3, timestamp=300.0))
    assert row["content"] == f"{ASK}\n\n{NOTE}"
    assert _shown(row) == ASK
    assert row["message_uid"] == "uid-ask"
    assert row["timestamp"] == 200.0


def test_two_hidden_notes_stay_hidden_and_a_later_ask_shows_alone():
    two = _merge(_note(), _note(uid="uid-note-2", row_id=2, timestamp=150.0))
    assert two["display_kind"] == "internal_notification"
    row = _merge(two, _plain(row_id=3, uid="uid-ask", timestamp=250.0))
    assert _shown(row) == ASK
    assert row["content"].startswith(NOTE) and row["content"].endswith(ASK)


def test_several_plain_messages_after_a_note_show_all_of_them_and_never_the_note():
    row = _merge(_note(), _plain(), _plain(MORE, uid="uid-more", row_id=3, timestamp=300.0))
    assert _shown(row) == f"{ASK}\n\n{MORE}"
    assert row["content"] == f"{NOTE}\n\n{ASK}\n\n{MORE}"


def test_a_note_between_two_asks_is_left_out_of_the_display():
    row = _merge(_plain(), _note(row_id=3, uid="uid-note", timestamp=250.0),
                 _plain(MORE, uid="uid-more", row_id=4, timestamp=300.0))
    assert _shown(row) == f"{ASK}\n\n{MORE}"


def test_plain_messages_alone_merge_as_before():
    row = _merge(_plain(), _plain(MORE, uid="uid-more", row_id=3, timestamp=300.0))
    assert _shown(row) == f"{ASK}\n\n{MORE}"
    assert "display_metadata" not in row


@pytest.mark.parametrize("kind", ["internal_notification", "hidden"])
def test_the_display_text_survives_a_stored_round_trip_of_the_row(kind):
    row = _merge(_note(kind=kind), _plain())
    stored = {key: row[key] for key in ("role", "content", "message_uid", "timestamp", "display_metadata")
              if key in row}
    assert _shown(stored) == ASK
    assert authored_user_text(stored, stored["content"]) == ASK


def _stored_welded(content=f"{NOTE}\n\n{ASK}"):
    return {"role": "user", "content": content, "message_uid": "uid-note", "timestamp": 100.0, "_row_id": 4,
            "_absorbed_message_uids": ["uid-ask"]}


def _originals():
    note = {**_note(), "_row_id": 1}
    ask = _plain()
    return note, ask


def test_a_row_stored_welded_shows_the_ask_in_the_slot_time_and_uid_of_its_original():
    note, ask = _originals()
    later = {"role": "assistant", "content": "booked", "message_uid": "uid-reply", "timestamp": 300.0}
    welded = _stored_welded()
    healed = with_welded_notes_resolved([note, ask, later, welded])
    assert [row["message_uid"] for row in healed] == ["uid-note", "uid-ask", "uid-reply"]
    resolved = healed[1]
    assert _shown(resolved) == ASK
    assert resolved["timestamp"] == 200.0
    assert resolved["_row_id"] == 4
    assert welded["content"] == f"{NOTE}\n\n{ASK}" and "display_metadata" not in welded


def test_a_welded_row_whose_ask_original_is_gone_drops_the_note_text_it_can_name():
    note, _ = _originals()
    healed = with_welded_notes_resolved([note, _stored_welded()])
    assert [_shown(row) for row in healed if not row.get("display_kind")] == [ASK]
    assert healed[0] is note


def test_a_welded_row_whose_note_original_is_gone_is_left_as_stored_because_its_first_row_may_be_typed():
    _, ask = _originals()
    welded = _stored_welded()
    assert with_welded_notes_resolved([ask, welded]) == [ask, welded]


def _two_notes_welded():
    second = {**_note(uid="uid-note-2", row_id=2, timestamp=150.0), "content": "Second note: slot 5 is free."}
    ask = _plain(row_id=3, timestamp=200.0)
    content = f"{NOTE}\n\n{second['content']}\n\n{ASK}"
    welded = {"role": "user", "content": content, "message_uid": "uid-note", "timestamp": 100.0, "_row_id": 9,
              "_absorbed_message_uids": ["uid-note-2", "uid-ask"]}
    return {**_note(), "_row_id": 1}, second, ask, welded


def test_a_welded_row_of_two_notes_shows_only_the_ask_when_every_original_is_stored():
    note, second, ask, welded = _two_notes_welded()
    healed = with_welded_notes_resolved([note, second, ask, welded])
    assert [_shown(row) for row in healed if not row.get("display_kind")] == [ASK]


def test_a_welded_row_with_one_of_two_notes_gone_is_never_read_with_the_missing_note_as_typed():
    note, _second, ask, welded = _two_notes_welded()
    rows = [note, ask, welded]
    assert with_welded_notes_resolved(rows) == rows


def test_a_row_merged_from_plain_messages_whose_first_original_is_gone_keeps_every_word():
    more = _plain(MORE, uid="uid-more", row_id=3, timestamp=300.0)
    merged = {"role": "user", "content": f"{ASK}\n\n{MORE}", "message_uid": "uid-ask", "timestamp": 200.0,
              "_absorbed_message_uids": ["uid-more"]}
    note = _note(uid="uid-other")
    rows = [note, more, merged]
    assert with_welded_notes_resolved(rows) == rows


def test_a_welded_row_with_no_originals_or_texts_that_do_not_add_up_is_left_as_stored():
    note, ask = _originals()
    welded = _stored_welded()
    assert with_welded_notes_resolved([welded]) == [welded]
    edited = _stored_welded(f"{NOTE}\n\nsomething else entirely")
    assert with_welded_notes_resolved([note, ask, edited]) == [note, ask, edited]


def test_two_plain_rows_stored_merged_are_never_taken_for_a_welded_note():
    first, second = _plain(), _plain(MORE, uid="uid-more", row_id=3, timestamp=300.0)
    merged = {"role": "user", "content": f"{ASK}\n\n{MORE}", "message_uid": "uid-ask", "timestamp": 200.0,
              "_absorbed_message_uids": ["uid-more"]}
    rows = [first, second, merged]
    assert with_welded_notes_resolved(rows) == rows
