"""``session.timeline`` after an in-place compaction welded a bot's hidden note into the person's row.

Failure cases this file pins:
- the note's text paints as the person's words (and the person's time and id are lost to the note's);
- a chat stored before the fix shows the same note;
- the person's own row is unreadable once its original is gone.
"""
import sqlite3
from contextlib import closing

import pytest

from gateway.session_timeline import load_timeline
from persistence.conversation.messages import ConversationRequest, NewMessage
from persistence_assembly import open_persistence, profile_scope
from session_rules.turns import _merge_consecutive_users
from tests.fixtures.storage_read import conversation
from tests.fixtures.storage_seed import seed_messages, seed_session

NOTE = 'Note from the planner bot: slot 4 is free.'
ASK = 'please book slot 4'
REPLY = 'booked'


@pytest.fixture
def db(tmp_path):
    store = open_persistence(profile_scope(home=tmp_path))
    seed_session(store, 's1', 'tui')
    yield store
    store.close()


def _seed(db, *rows):
    return seed_messages(db, 's1', *rows)


def _entries(db):
    return list(load_timeline('owned', db.messages, 's1', None).entries)


def _compact_in_place(db):
    live = conversation(db, 's1', ConversationRequest(include_row_ids=True))
    repaired, repairs = _merge_consecutive_users(live)
    assert repairs
    db.messages.compact('s1', [NewMessage.from_live(message) for message in repaired],
                        watermark=db.messages.active_watermark('s1'))


def _shown(entries):
    return [(entry['role'], entry['text']) for entry in entries if entry.get('display_kind') != 'internal_notification']


def _ask_then_reply(db):
    _seed(db, {'role': 'user', 'content': NOTE, 'display_kind': 'internal_notification', 'timestamp': 100.0},
          {'role': 'user', 'content': ASK, 'timestamp': 200.0},
          {'role': 'assistant', 'content': REPLY, 'timestamp': 300.0})


def test_a_hidden_note_welded_into_an_ask_never_paints_and_the_ask_keeps_its_time_and_id(db):
    _ask_then_reply(db)
    [_note_entry, before_ask, _reply] = _entries(db)
    _compact_in_place(db)
    entries = _entries(db)
    assert _shown(entries) == [('user', ASK), ('assistant', REPLY)]
    [ask] = [entry for entry in entries if entry['text'] == ASK]
    assert ask['timestamp'] == 200.0
    assert ask['id'] == before_ask['id']
    assert 'display_kind' not in ask
    assert not any(NOTE in str(entry) for entry in entries if entry.get('display_kind') != 'internal_notification')


def test_a_welded_row_stored_before_the_fix_shows_the_ask_from_its_originals(db):
    _ask_then_reply(db)
    [_note_entry, before_ask, _reply] = _entries(db)
    live = conversation(db, 's1', ConversationRequest(include_row_ids=True))
    [note, ask, _] = live
    welded = {**note, 'content': f'{NOTE}\n\n{ASK}', 'role': 'user', '_row_id': ask['_row_id']}
    welded.pop('display_kind')
    welded['_absorbed_message_uids'] = [ask['message_uid']]
    db.messages.compact('s1', [NewMessage.from_live(welded), NewMessage.from_live(live[2])],
                        watermark=db.messages.active_watermark('s1'))
    entries = _entries(db)
    assert _shown(entries) == [('user', ASK), ('assistant', REPLY)]
    [ask] = [entry for entry in entries if entry['text'] == ASK]
    assert ask['id'] == before_ask['id']
    assert ask['timestamp'] == 200.0
    assert not any(NOTE in str(entry) for entry in entries if entry.get('display_kind') != 'internal_notification')


def test_the_ask_still_paints_alone_after_the_store_is_reopened(db, tmp_path):
    _ask_then_reply(db)
    [_note_entry, before_ask, _reply] = _entries(db)
    _compact_in_place(db)
    db.close()
    reopened = open_persistence(profile_scope(home=tmp_path))
    try:
        entries = _entries(reopened)
    finally:
        reopened.close()
    assert _shown(entries) == [('user', ASK), ('assistant', REPLY)]
    [ask] = [entry for entry in entries if entry['text'] == ASK]
    assert ask['id'] == before_ask['id'] and ask['timestamp'] == 200.0


def test_the_session_preview_of_a_welded_row_is_the_ask(db):
    _seed(db, {'role': 'user', 'content': f'{NOTE}\n\n{ASK}', 'timestamp': 100.0,
               'display_metadata': {'person_words': ASK}})
    assert db.sessions.previews_for(['s1'])['s1'] == ASK


def test_search_never_takes_the_note_for_the_asks_words(db):
    _ask_then_reply(db)
    _compact_in_place(db)
    assert not [hit for hit in db.search.search_messages('free', role_filter=['user']) if 'please book' in hit.snippet]
    hits = db.search.search_messages('book', role_filter=['user'])
    assert hits and all('planner' not in hit.snippet for hit in hits)


def _stored_welded(db, tmp_path, *, gone=()):
    _seed(db, {'role': 'user', 'content': NOTE, 'display_kind': 'internal_notification', 'timestamp': 100.0,
               'message_uid': 'uid-note'},
          {'role': 'user', 'content': ASK, 'timestamp': 200.0, 'message_uid': 'uid-ask'})
    welded = {'role': 'user', 'content': f'{NOTE}\n\n{ASK}', 'timestamp': 100.0, 'message_uid': 'uid-note',
              '_absorbed_message_uids': ['uid-ask']}
    db.messages.compact('s1', [NewMessage.from_live(welded)], watermark=db.messages.active_watermark('s1'))
    [path] = [found for found in tmp_path.rglob('*.db')]
    with closing(sqlite3.connect(path)) as raw:
        for uid in gone:
            raw.execute('DELETE FROM messages WHERE message_uid = ? AND (active = 0 OR display_kind IS NOT NULL OR role = ?)',
                        (uid, 'user'))
        raw.commit()


@pytest.mark.parametrize('gone', [(), ('uid-ask',)], ids=['both-originals', 'ask-original-gone'])
def test_the_session_preview_of_a_legacy_welded_row_is_the_ask(db, tmp_path, gone):
    _stored_welded(db, tmp_path, gone=gone)
    assert db.sessions.previews_for(['s1'])['s1'] == ASK


def test_a_session_of_notes_alone_still_previews_the_note(db):
    _seed(db, {'role': 'user', 'content': NOTE, 'display_kind': 'internal_notification', 'timestamp': 100.0})
    assert db.sessions.previews_for(['s1'])['s1'] == NOTE
