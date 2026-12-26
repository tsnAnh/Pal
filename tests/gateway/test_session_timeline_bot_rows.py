"""A bot's message keeps its own row through replay and compaction, so the reply to it stays in its exchange.

Failure cases this file pins:
- the message is joined into the user row before it (a notice, a cron marker, another bot) and vanishes;
- a notice after it is joined into it and loses its own row;
- the person's own message is joined with one and stops showing;
- a store that already holds such a joined row still shows the reply with no message before it.
"""
import json
import sqlite3
from contextlib import closing
from types import SimpleNamespace

import pytest

from gateway.session_bot_thread_links import project_links
from gateway.session_legacy_db import authority_session_db
from gateway.session_timeline import load_timeline
from persistence.conversation.messages import ConversationRequest, NewMessage
from persistence.sqlite.conversation._store.joined_rows import JOINED_ROWS_REPAIR_DONE
from persistence_assembly import open_persistence, profile_scope
from session_rules.turns import MERGED_DURABLE_ROWS, repair_message_sequence
from tests.fixtures.storage_read import conversation
from tests.fixtures.storage_seed import seed_messages, seed_session
from tools import bot_thread_identity as identity
from tools import bot_thread_ledger as ledger

FIRST, SECOND = 'a' * 64, 'b' * 64
BOTS = {
    name: identity.CounterpartRef(
        lane=identity.Lane.local, origin='', profile=name, handle=name, display_name=name.title())
    for name in ('beta', 'gamma')}


def _bot(name, delivery_id, text):
    return {'role': 'user', 'content': f'Message from {name.title()} (@{name}): {text}',
            'platform_message_id': f'bot:{delivery_id}', 'display_kind': 'internal_notification'}


NOTICE = {'role': 'user', 'content': 'A background job finished.', 'display_kind': 'internal_notification'}
CRON = {'role': 'user', 'content': 'The morning job ran.', 'display_kind': 'hidden'}
ASK = {'role': 'user', 'content': 'please book slot 4'}
ASKS = {
    'person-then-bot': [ASK, _bot('beta', FIRST, 'ping')],
    'notice-then-person': [NOTICE, ASK],
    'notice-then-bot': [NOTICE, _bot('beta', FIRST, 'ping')],
    'bot-then-notice': [_bot('beta', FIRST, 'ping'), NOTICE],
    'two-bots': [_bot('beta', FIRST, 'ping'), _bot('gamma', SECOND, 'status?')],
    'cron-then-bot': [CRON, _bot('beta', FIRST, 'ping')],
}
REPLY = {'role': 'assistant', 'content': 'pong'}


@pytest.fixture
def home(tmp_path):
    return tmp_path


@pytest.fixture
def db(home):
    store = open_persistence(profile_scope(home=home))
    seed_session(store, 's1', 'tui')
    yield store
    store.close()


def _rows(asks):
    return [{**row, 'message_uid': f'uid-{index}', 'timestamp': 100.0 + index}
            for index, row in enumerate([*asks, REPLY])]


def _ledger(home, asks):
    for row in asks:
        if delivery := row.get('platform_message_id'):
            name = row['content'].split('(@')[1].split(')')[0]
            ledger.record_message(home, ledger.ExchangeKey.of(ledger.Direction.inbound, delivery.removeprefix('bot:')),
                                  BOTS[name], 'ping', status=ledger.Status.delivered, anchor_session_id='s1')


def _replay(db):
    return conversation(db, 's1', ConversationRequest(repair_alternation=True, include_row_ids=True))


def _compact(db, live, **kwargs):
    db.messages.compact('s1', [NewMessage.from_live(message) for message in live],
                        watermark=db.messages.active_watermark('s1'), **kwargs)


def _painted(db):
    return [(entry['role'], entry['id'])
            for entry in load_timeline('owned', db.messages, 's1', None).entries]


def _assert_every_row_and_the_reply_in_its_exchange(db, home, asks):
    rows = _rows(asks)
    assert _painted(db) == [(row['role'], row['message_uid']) for row in rows]
    links = project_links(authority_session_db(SimpleNamespace(persistence=db)), home, ['s1'])
    bot_uids = [row['message_uid'] for row in rows if row.get('platform_message_id')]
    assert [link.anchor_uid for link in links][:1] == bot_uids[:1]
    if bot_uids:
        assert rows[-1]['message_uid'] in [covered.uid for link in links for covered in link.covered]


@pytest.mark.parametrize('asks', ASKS.values(), ids=ASKS.keys())
def test_each_inbound_row_survives_replay_and_compaction(db, home, asks):
    seed_messages(db, 's1', *_rows(asks))
    _ledger(home, asks)
    live = _replay(db)
    repair_message_sequence(None, live)
    _compact(db, live, carried_tail_count=len(live))
    _assert_every_row_and_the_reply_in_its_exchange(db, home, asks)
    assert [row['content'] for row in _replay(db)] == [row['content'] for row in _rows(asks)]


def _joined(asks):
    """The row an earlier build stored in place of *asks*: the first one's identity, both texts."""
    first, second = _rows(asks)[:2]
    return {**first, 'content': f"{first['content']}\n\n{second['content']}",
            '_absorbed_message_uids': [second['message_uid']], MERGED_DURABLE_ROWS: 2}


def _as_stored_by_an_earlier_build(home):
    [path] = home.rglob('state.db')
    with closing(sqlite3.connect(path)) as raw:
        raw.execute('DELETE FROM state_meta WHERE key = ?', (JOINED_ROWS_REPAIR_DONE,))
        raw.commit()


@pytest.mark.parametrize('tail', [False, True], ids=['summarized', 'carried-tail'])
@pytest.mark.parametrize('asks', ASKS.values(), ids=ASKS.keys())
def test_a_row_already_joined_in_the_store_is_split_again_on_the_next_open(db, home, asks, tail):
    seed_messages(db, 's1', *_rows(asks))
    _ledger(home, asks)
    live = _replay(db)
    _compact(db, [_joined(asks), {**live[-1]}], carried_tail_count=2 if tail else 0)
    model_bytes = [row['content'] for row in _replay(db)]
    db.close()
    _as_stored_by_an_earlier_build(home)
    reopened = open_persistence(profile_scope(home=home))
    try:
        _assert_every_row_and_the_reply_in_its_exchange(reopened, home, asks)
        assert [row['content'] for row in _replay(reopened)] == model_bytes
    finally:
        reopened.close()


def _compact_again(db, round_, keep=8):
    carried = _replay(db)[-keep:]
    _compact(db, [{'role': 'user', 'content': 'summary', 'display_kind': 'hidden', 'message_uid': f'uid-summary-{round_}'},
                  *carried], carried_tail_count=len(carried))


def _build_a_join_behind_answered_turns(db, home, compactions):
    bot = _bot('beta', FIRST, 'ping')
    turns = [row for n in range(1, 11)
             for row in ({'role': 'user', 'content': f'ask {n}'}, {'role': 'assistant', 'content': f'answer {n}'})]
    stored = [{**row, 'message_uid': f'uid-{index}', 'timestamp': 100.0 + index}
              for index, row in enumerate([*turns, NOTICE, bot, REPLY])]
    reply = stored.pop()
    seed_messages(db, 's1', *stored)
    _ledger(home, [bot])
    live = _replay(db)
    notice_row, bot_row = live[-2:]
    joined = {**notice_row, 'content': f"{NOTICE['content']}\n\n{bot['content']}",
              '_absorbed_message_uids': [bot_row['message_uid']], '_absorbed_row_ids': [bot_row['_row_id']],
              MERGED_DURABLE_ROWS: 2}
    tail = [*live[-8:-2], joined]
    _compact(db, [{'role': 'user', 'content': 'summary', 'display_kind': 'hidden', 'message_uid': 'uid-summary'},
                  *tail], carried_tail_count=len(tail))
    seed_messages(db, 's1', reply)
    for round_ in range(1, compactions):
        _compact_again(db, round_)
    return [row['content'] for row in [*stored, reply]], bot_row['message_uid'], reply['message_uid']


def _assert_split_in_place(store, home, wanted, bot_uid, reply_uid, model):
    assert [entry['text'] for entry in load_timeline('owned', store.messages, 's1', None).entries
            if entry['text'] != 'summary'] == wanted
    history = store.messages.read_resume_conversations('s1').display
    assert [m.as_openai_message()['content'] for m in history
            if m.as_openai_message()['content'] != 'summary'] == wanted
    [link] = project_links(authority_session_db(SimpleNamespace(persistence=store)), home, ['s1'])
    assert (link.anchor_uid, reply_uid in [row.uid for row in link.covered]) == (bot_uid, True)
    assert [row['content'] for row in _replay(store)] == model


@pytest.mark.parametrize('compactions', [1, 2, 3])
def test_a_join_carried_behind_answered_turns_is_split_in_place(db, home, compactions):
    wanted, bot_uid, reply_uid = _build_a_join_behind_answered_turns(db, home, compactions)
    model = [row['content'] for row in _replay(db)]
    db.close()
    _as_stored_by_an_earlier_build(home)
    reopened = open_persistence(profile_scope(home=home))
    try:
        _assert_split_in_place(reopened, home, wanted, bot_uid, reply_uid, model)
        for round_ in range(10, 13):
            _compact_again(reopened, round_)
            _assert_split_in_place(reopened, home, wanted, bot_uid, reply_uid, model)
    finally:
        reopened.close()


def _a_stored_bot_message_and_a_live_one_to_the_same_bot(db, home):
    sent, call_id, process_id = 'c' * 64, 'call-1', 'proc_1'
    call = {'id': call_id, 'type': 'function', 'function': {'name': 'message_agent', 'arguments': '{}'}}
    stored = [
        {'role': 'user', 'content': 'how are the sets going'},
        {'role': 'assistant', 'content': 'two sets are planned'},
        ASK,
        {'role': 'user', 'content': 'Message from Designer (@designer): brief received',
         'display_kind': 'internal_notification'},
        {'role': 'assistant', 'content': 'the images are in production'},
        {'role': 'user', 'content': 'send the final brief', 'display_kind': 'hidden'},
        {'role': 'assistant', 'content': '', 'tool_calls': [call]},
        {'role': 'tool', 'tool_call_id': call_id, 'tool_name': 'message_agent',
         'content': json.dumps({'status': 'queued', 'delivery_id': sent, 'process_id': process_id})},
        {'role': 'assistant', 'content': 'Message sent.'},
        {'role': 'user', 'content': f'[IMPORTANT: Background process {process_id} completed normally (exit code 0).\n]',
         'display_kind': 'process_complete'},
        {'role': 'assistant', 'content': 'brief received, generating'},
    ]
    seed_messages(db, 's1', *[{**row, 'message_uid': f'uid-{n}', 'timestamp': 100.0 + n}
                              for n, row in enumerate(stored)])
    key = ledger.ExchangeKey.of(ledger.Direction.outbound, sent)
    designer = identity.CounterpartRef(
        lane=identity.Lane.local, origin='', profile='designer', handle='designer', display_name='Designer')
    ledger.record_message(home, key, designer, 'final brief', status=ledger.Status.delivered, anchor_session_id='s1')
    ledger.record_outcome(home, key, ledger.Outcome(ledger.Status.answered, reply='brief received'))


def test_two_real_exchanges_with_one_bot_stay_two_rows_after_three_compactions_and_the_repair(db, home):
    _a_stored_bot_message_and_a_live_one_to_the_same_bot(db, home)
    *earlier, ask, notice, rest_1, rest_2, rest_3, rest_4, rest_5, rest_6, rest_7 = _replay(db)
    rest = [rest_1, rest_2, rest_3, rest_4, rest_5, rest_6, rest_7]
    joined = {**ask, 'content': f"{ask['content']}\n\n{notice['content']}",
              '_absorbed_message_uids': [notice['message_uid']], '_absorbed_row_ids': [notice['_row_id']],
              MERGED_DURABLE_ROWS: 2}
    _compact(db, [{'role': 'user', 'content': 'summary', 'display_kind': 'hidden', 'message_uid': 'uid-summary'},
                  *earlier, joined, *rest], carried_tail_count=len(earlier) + 1 + len(rest))
    for round_ in range(1, 3):
        _compact_again(db, round_, keep=10)
    db.close()
    _as_stored_by_an_earlier_build(home)
    reopened = open_persistence(profile_scope(home=home))
    try:
        painted = [(entry['id'], entry['text'].split('\n')[0])
                   for entry in load_timeline('owned', reopened.messages, 's1', None).entries
                   if entry['role'] == 'user' and entry['text'] != 'summary']
        assert painted == [
            ('uid-0', 'how are the sets going'), ('uid-2', 'please book slot 4'),
            ('uid-3', 'Message from Designer (@designer): brief received'),
            ('uid-9', '[IMPORTANT: Background process proc_1 completed normally (exit code 0).')]
        links = project_links(authority_session_db(SimpleNamespace(persistence=reopened)), home, ['s1'])
        assert [(link.counterpart.handle, link.count, link.anchor_uid, [row.uid for row in link.covered])
                for link in links] == [('designer', 2, 'uid-7', ['uid-6', 'uid-7', 'uid-9'])]
    finally:
        reopened.close()


def test_a_store_the_earlier_repair_already_ran_on_is_repaired_again(db, home):
    wanted, bot_uid, reply_uid = _build_a_join_behind_answered_turns(db, home, 3)
    model = [row['content'] for row in _replay(db)]
    db.close()
    _as_stored_by_an_earlier_build(home)
    open_persistence(profile_scope(home=home)).close()
    [path] = home.rglob('state.db')
    with closing(sqlite3.connect(path)) as raw:
        raw.execute('UPDATE messages SET compacted = 1 WHERE absorbed_message_uids IS NOT NULL AND active = 0')
        raw.execute("DELETE FROM state_meta WHERE key = 'joined_user_rows_repair_3'")
        raw.execute("INSERT OR IGNORE INTO state_meta (key, value) VALUES ('joined_user_rows_repair_2', '1')")
        raw.commit()
    reopened = open_persistence(profile_scope(home=home))
    try:
        _assert_split_in_place(reopened, home, wanted, bot_uid, reply_uid, model)
    finally:
        reopened.close()
