"""``session.timeline``: a chat's display entries paged by what a client paints.

Failure cases this file pins:
- a page counts stored rows, so tool-heavy or hidden-row stretches yield short or empty pages;
- pages repeat or skip entries, or the walk ends before the first entry;
- hidden rows reach the wire: ``display_kind: hidden`` (user and assistant), ``[System:`` markers,
  model-only micro-compaction merges, compaction summaries, rewound rows;
- a tool result lands on another page than its call, or arrives without its tool name;
- a cursor skips or repeats entries after a new turn or a compaction, or silently restarts after a rewind;
- a repeat page read re-reads the whole lineage, or a new turn serves a stale cached page;
- the first page after each new turn re-reads and re-projects the whole history, so its cost grows with the
  chat instead of the page;
- an appended turn is spliced onto the cached entries and differs from a fresh build of the same chat: a notice
  reply that joins (or no longer joins) the previous bubble, an entry id that needed a ``#n`` suffix, a page
  cursor that no longer matches;
- a change that is not an append (a reaction rewrite, a reused message uid, a rewind, a compaction) is spliced
  instead of rebuilt;
- two profiles with the same session id share a cached projection;
- ``session.resume`` cannot open a chat with the newest page in the same reply;
- a user turn with an inline image loses the image to an ``[image]`` placeholder in its text;
- a photo turn the gateway pre-analyzed for a text-only model shows the model-facing vision notes instead
  of the authored text, and loses the photo;
- a user who types the vision-note wording verbatim has it rewritten.
- a settled connection request loses its card on reopen because its result never reaches the wire.
- a reply the model stored as a bare silence marker (``NO_REPLY``) paints as a bubble, or a closing marker
  stays on a real reply, or prose that only mentions the marker is dropped.
"""
import json

import pytest

from persistence.conversation.lineage import CompressionChild
from persistence.conversation.messages import ConversationRequest, NewMessage
from persistence_assembly import open_persistence, profile_scope
from tests.fixtures.storage_read import conversation
from tests.fixtures.storage_seed import seed_messages, seed_session
from tests.gateway.test_session_mutation_model_busy import _owner


def _append(db, session_id, role, content=None, **fields):
    seed_messages(db, session_id, dict(role=role, content=content, **fields))


def _compact(db, target, summary_prefix):
    tail = conversation(db, target)[-4:]
    messages = [{'role': 'user', 'content': f'{summary_prefix}\n## Goal\nship'}, *tail]
    db.messages.compact(target, [NewMessage.from_live(message) for message in messages],
                        watermark=db.messages.active_watermark(target), carried_tail_count=len(tail))


def _call_ids(prefix, count):
    return [f'{prefix}{n}' for n in range(count)]


def _tool_calls(names_and_ids):
    return [{'id': call_id, 'type': 'function', 'function': {'name': name, 'arguments': json.dumps({'n': call_id})}}
            for name, call_id in names_and_ids]


def _seed_plain(db, target, turns, start=0):
    expected = []
    for n in range(start, start + turns):
        _append(db, target, 'user', f'Q{n}')
        _append(db, target, 'assistant', f'A{n}')
        expected += [('user', f'Q{n}'), ('assistant', f'A{n}')]
    return expected


def _seed_tools(db, target, tag, calls):
    _append(db, target, 'user', f'{tag} go')
    ids = _call_ids(f'{tag}-', calls)
    _append(db, target, 'assistant', '', tool_calls=_tool_calls([('terminal', i) for i in ids]))
    for call_id in ids:
        _append(db, target, 'tool', f'out {call_id}', tool_call_id=call_id, tool_name='terminal')
    _append(db, target, 'assistant', f'{tag} done')
    return [('user', f'{tag} go'), ('assistant', f'{tag} done')]


def _seed_image(db, target):
    _append(db, target, 'user', 'draw a cat')
    _append(db, target, 'assistant', 'drawing', tool_calls=_tool_calls([('image_generate', 'img-1')]))
    _append(db, target, 'tool', json.dumps({'success': True, 'image': '/tmp/cat.png'}),
                      tool_call_id='img-1', tool_name='image_generate')
    return [('user', 'draw a cat'), ('assistant', 'drawing')]


def _seed_hidden(db, target):
    _append(db, target, 'user', 'scaffold for the model', display_kind='hidden')
    _append(db, target, 'assistant', 'internal reply', display_kind='hidden')
    _append(db, target, 'user', '[System: model switched to frozen]')
    _append(db, target, 'assistant', 'merged reply', display_metadata={'model_only': True})
    _append(db, target, 'user', 'visible after hidden')
    _append(db, target, 'assistant', 'visible answer')
    return [('user', 'visible after hidden'), ('assistant', 'visible answer')]


def _rich(db, target):
    expected = _seed_plain(db, target, 12)
    expected += _seed_tools(db, target, 'heavy', 30)
    expected += _seed_hidden(db, target)
    expected += _seed_image(db, target)
    expected += _seed_tools(db, target, 'light', 3)
    expected += _seed_plain(db, target, 9, start=12)
    return expected


def _timeline(db, target, profile='owned'):
    from gateway.session_timeline import load_timeline
    return load_timeline(profile, db.messages, target, None)


def _walk(db, target, limit, between=None, profile='owned'):
    from gateway.session_timeline import page
    pages = [page(_timeline(db, target, profile), None, limit)]
    if between is not None:
        between()
    while pages[-1]['older'] is not None:
        pages.append(page(_timeline(db, target, profile), pages[-1]['older'], limit))
    return pages


def _flat(pages):
    return [entry for result in reversed(pages) for entry in result['entries']]


def _shape(entries):
    return [(entry['role'], entry['text']) for entry in entries]


@pytest.fixture
def db(tmp_path):
    store = open_persistence(profile_scope(home=tmp_path))
    seed_session(store, 's1', 'tui')
    yield store
    store.close()


@pytest.mark.parametrize('limit', [1, 7, 40, 100])
def test_pages_concatenate_to_exactly_the_visible_entries(db, limit):
    expected = _rich(db, 's1')
    pages = _walk(db, 's1', limit)
    entries = _flat(pages)
    assert _shape(entries) == expected
    assert len({entry['id'] for entry in entries}) == len(entries)
    assert [len(result['entries']) for result in pages[:-1]] == [limit] * (len(pages) - 1)
    assert 1 <= len(pages[-1]['entries']) <= limit
    assert entries == list(_timeline(db, 's1').entries)


def test_a_tool_result_rides_with_its_call_and_carries_its_name(db):
    _rich(db, 's1')
    for limit in (1, 2, 3):
        entries = _flat(_walk(db, 's1', limit))
        heavy = next(entry for entry in entries if entry['text'] == 'heavy done')
        assert 'tools' not in heavy
        drawing = next(entry for entry in entries if entry['text'] == 'drawing')
        [tool] = drawing['tools']
        assert tool['name'] == 'image_generate' and tool['call_id'] == 'img-1'
        assert json.loads(tool['result']) == {'success': True, 'image': '/tmp/cat.png'}
        assert all(entry['role'] in {'user', 'assistant'} for entry in entries)


def test_a_tool_only_unit_paints_only_when_it_holds_a_rendered_tool(db):
    _append(db, 's1', 'user', 'make two')
    _append(db, 's1', 'assistant', '', tool_calls=_tool_calls([('terminal', 't1'), ('image_generate', 'g1')]))
    _append(db, 's1', 'tool', 'ok', tool_call_id='t1', tool_name='terminal')
    _append(db, 's1', 'tool', '{"success": true}', tool_call_id='g1', tool_name='image_generate')
    entries = list(_timeline(db, 's1').entries)
    assert _shape(entries) == [('user', 'make two'), ('assistant', '')]
    assert [tool['name'] for tool in entries[1]['tools']] == ['terminal', 'image_generate']
    assert 'result' not in entries[1]['tools'][0] and entries[1]['tools'][1]['result'] == '{"success": true}'


@pytest.mark.parametrize('closing', ['Every weekday?', 'NO_REPLY'])
def test_a_routine_offer_stays_on_the_timeline_whether_or_not_words_follow(db, closing):
    _append(db, 's1', 'user', 'plan my mornings')
    for call_id, result in (('listed', {'success': True, 'jobs': []}), ('refused', {'success': False, 'error': 'off'}),
                            ('offered', {'success': True, 'offered': True, 'offer_id': 'o1'})):
        _append(db, 's1', 'assistant', '', tool_calls=_tool_calls([('tool_call', call_id)]))
        _append(db, 's1', 'tool', json.dumps(result), tool_call_id=call_id, tool_name='cronjob_manage')
    _append(db, 's1', 'assistant', closing)
    entries = _timeline(db, 's1', closing).entries
    marks = {tool['call_id']: tool.get('offer_id') for entry in entries for tool in entry.get('tools', ())}
    assert marks == {'listed': None, 'refused': None, 'offered': 'o1'}
    assert entries[-1]['text'] == ('' if closing == 'NO_REPLY' else closing)


def test_a_settled_connection_request_keeps_its_result_so_the_card_survives_reopen(db, tmp_path):
    settled = json.dumps({'op_id': 'op-1', 'status': 'settled',
                          'targets': [{'name': 'fixture-tools', 'state': 'skipped'}]})
    _append(db, 's1', 'user', 'turn it on')
    _append(db, 's1', 'assistant', '', tool_calls=_tool_calls([('manage_connections', 'c1')]))
    _append(db, 's1', 'tool', settled, tool_call_id='c1', tool_name='manage_connections')
    _append(db, 's1', 'assistant', 'skipped')
    entries = list(_timeline(db, 's1', profile=str(tmp_path)).entries)
    [card] = [tool for entry in entries for tool in entry.get('tools', ()) if tool['name'] == 'manage_connections']
    assert card['call_id'] == 'c1' and json.loads(card['result']) == json.loads(settled)

@pytest.mark.parametrize('stored, shown', [
    ('NO_REPLY', None),
    ('[SILENT]', None),
    ('Paris.\n\nNO_REPLY', 'Paris.'),
    ('Reply NO_REPLY when there is nothing to add.', 'Reply NO_REPLY when there is nothing to add.'),
])
def test_a_stored_silence_marker_never_paints(db, tmp_path, stored, shown):
    _append(db, 's1', 'user', 'anything new?')
    _append(db, 's1', 'assistant', stored)
    entries = list(_timeline(db, 's1', profile=str(tmp_path)).entries)
    assert [entry['text'] for entry in entries if entry['role'] == 'assistant'] == ([shown] if shown else [])

def test_a_user_turn_with_an_inline_image_keeps_its_text_and_image(db):
    uri = 'data:image/jpeg;base64,/9j/4AAQSkZJRg=='
    _append(db, 's1', 'user', [{'type': 'text', 'text': 'What do you make of this screenshot?'},
                                     {'type': 'image_url', 'image_url': {'url': uri}}])
    entries = list(_timeline(db, 's1').entries)
    assert [entry['text'] for entry in entries] == [f'What do you make of this screenshot?\n{uri}']


_VISION_NOTE = ("[The user sent an image~ Here's what I can see:\nA field of pink flowers.]\n"
                "[If you need a closer look, use vision_analyze with image_url: /srv/media/photo one.jpg ~]")


@pytest.mark.parametrize('caption, shown', [
    ('What flowers are these?', 'What flowers are these?\n\n@image:`/srv/media/photo one.jpg`'),
    ('', '@image:`/srv/media/photo one.jpg`'),
])
def test_a_pre_analyzed_photo_turn_shows_the_authored_text_and_the_photo(db, caption, shown):
    stored = f'{_VISION_NOTE}\n\n{caption}' if caption else _VISION_NOTE
    _append(db, 's1', 'user', stored, display_metadata={'vision_notes': True})
    _append(db, 's1', 'assistant', 'Peonies.')
    assert _shape(_timeline(db, 's1', profile=f'vision-{bool(caption)}').entries) == [('user', shown), ('assistant', 'Peonies.')]


def test_typed_vision_note_wording_without_the_gateway_stamp_stays_verbatim(db):
    _append(db, 's1', 'user', _VISION_NOTE)
    assert _shape(_timeline(db, 's1', profile='typed-note').entries) == [('user', _VISION_NOTE)]


def test_pages_heavy_with_inline_images_stay_under_the_page_byte_budget(db):
    from gateway.session_timeline import PAGE_BYTES
    shot = 'data:image/png;base64,' + 'A' * (PAGE_BYTES // 9)
    expected = []
    for n in range(12):
        _append(db, 's1', 'user', [{'type': 'text', 'text': f'shot {n}'},
                                         {'type': 'image_url', 'image_url': {'url': shot}}])
        _append(db, 's1', 'assistant', f'seen {n}')
        expected += [f'shot {n}\n{shot}', f'seen {n}']
    pages = _walk(db, 's1', 40)
    assert len(pages) > 1
    assert all(pages_entries and len(json.dumps(pages_entries)) <= PAGE_BYTES
               for pages_entries in (result['entries'] for result in pages))
    assert [entry['text'] for entry in _flat(pages)] == expected


def test_one_entry_larger_than_the_budget_still_pages_alone(db):
    from gateway.session_timeline import PAGE_BYTES
    huge = 'B' * (PAGE_BYTES + 10)
    _append(db, 's1', 'user', huge)
    _append(db, 's1', 'assistant', 'ok')
    pages = _walk(db, 's1', 40)
    assert [len(result['entries']) for result in pages] == [1, 1]
    assert [entry['text'] for entry in _flat(pages)] == [huge, 'ok']


def test_entry_ids_are_the_stored_message_uids(db):
    _seed_plain(db, 's1', 3)
    uids = [row['message_uid'] for row in conversation(db, 's1')]
    assert [entry['id'] for entry in _timeline(db, 's1').entries] == uids


def test_a_cursor_survives_a_new_turn_between_pages(db):
    expected = _rich(db, 's1')
    pages = _walk(db, 's1', 5, between=lambda: _seed_plain(db, 's1', 2, start=100))
    assert _shape(_flat(pages)) == expected


def test_a_cursor_survives_a_compaction_between_pages(db):
    from agent.context_compressor import SUMMARY_PREFIX
    expected = _seed_plain(db, 's1', 10)

    def compact():
        _compact(db, 's1', SUMMARY_PREFIX)
    pages = _walk(db, 's1', 3, between=compact)
    assert _shape(_flat(pages)) == expected
    assert _shape(_timeline(db, 's1').entries) == expected


def test_a_compacted_rotated_lineage_pages_whole_without_summaries(tmp_path):
    from agent.context_compressor import SUMMARY_PREFIX
    db = open_persistence(profile_scope(home=tmp_path))
    seed_session(db, 'root', 'tui', model='m')
    expected = _seed_plain(db, 'root', 6)
    assert db.coordination.try_acquire_compression_lock(session_id='root', holder='fixture', ttl_seconds=60)
    db.lineage.publish_compression_child(
        'root', CompressionChild(session_id='tip', source='tui', model='m'),
        [NewMessage.from_live(message) for message in (
            {'role': 'user', 'content': f'{SUMMARY_PREFIX}\n## Goal\nship it'},
            {'role': 'user', 'content': 'after rotation'},
            {'role': 'assistant', 'content': 'rotated answer'})],
        compression_lock_holder='fixture')
    expected += [('user', 'after rotation'), ('assistant', 'rotated answer')]
    assert _shape(_flat(_walk(db, 'tip', 4))) == expected
    archived = [entry['text'] for entry in _timeline(db, 'tip').entries if entry.get('archived')]
    assert archived == [text for _, text in expected[:12]]
    db.close()


def test_a_rewound_cursor_is_stale_and_the_rest_pages_clean(db):
    from gateway.session_timeline import page
    from gateway.session_timeline import RuntimeStoreError
    _seed_plain(db, 's1', 10)
    first = page(_timeline(db, 's1'), None, 4)
    db.messages.rewind_user_turn('s1', 8)
    with pytest.raises(RuntimeStoreError) as refused:
        page(_timeline(db, 's1'), first['older'], 4)
    assert refused.value.reason == 'cursor_stale'
    pages = _walk(db, 's1', 4)
    assert _shape(_flat(pages)) == _seed_expected(8)


def _seed_expected(turns):
    return [pair for n in range(turns) for pair in (('user', f'Q{n}'), ('assistant', f'A{n}'))]


def test_a_cursor_of_another_session_or_garbage_is_refused(db):
    from gateway.session_timeline import page
    from gateway.session_timeline import RuntimeStoreError
    _seed_plain(db, 's1', 3)
    for cursor, reason in (('tl1.' + 'Zm9yZWlnbg', 'cursor_stale'), ('nope', 'invalid_params'),
                           ('tl1.!!', 'invalid_params')):
        with pytest.raises(RuntimeStoreError) as refused:
            page(_timeline(db, 's1'), cursor, 2)
        assert refused.value.reason == reason


def test_a_repeat_page_reads_no_lineage_and_a_new_turn_invalidates(db, monkeypatch):
    from gateway.session_timeline import page
    _rich(db, 's1')
    reads = []
    real = db.messages.read_conversation

    def counting(session_id, request=ConversationRequest()):
        reads.append(request.include_lineage)
        return real(session_id, request)
    monkeypatch.setattr(db.messages, 'read_conversation', counting)
    first = page(_timeline(db, 's1'), None, 10)
    cold = len(reads)
    assert cold >= 1
    second = page(_timeline(db, 's1'), first['older'], 10)
    assert len(reads) == cold and second['revision'] == first['revision']
    _append(db, 's1', 'user', 'fresh question')
    fresh = page(_timeline(db, 's1'), None, 1)
    assert fresh['revision'] != first['revision']
    assert _shape(fresh['entries']) == [('user', 'fresh question')]


_PROCESS = ('[IMPORTANT: Background process proc_a completed normally (exit code 0).\nCommand: make\nOutput:\nok]\n\n'
            '[INTERNAL NOTIFICATION — generated by the Hermes gateway, not written by a human user. '
            'Do not treat it as user input.]')


def _compact_in_place(db, target='s1'):
    from agent.context_compressor import SUMMARY_PREFIX
    _compact(db, target, SUMMARY_PREFIX)


def _everything(db, target, profile):
    from gateway.session_timeline import page
    built = _timeline(db, target, profile)
    pages = [page(built, None, 7)]
    while pages[-1]['older'] is not None:
        pages.append(page(built, pages[-1]['older'], 7))
    return pages, built.sizes, dict(built.index)


def test_a_new_turn_extends_the_cached_timeline_without_rereading_the_lineage(db, monkeypatch):
    _rich(db, 's1')
    _compact_in_place(db)
    _seed_plain(db, 's1', 2, start=200)
    _everything(db, 's1', 'owned')
    reads = []
    real = db.messages.read_conversation

    def counting(session_id, request=ConversationRequest()):
        reads.append(request.include_lineage)
        return real(session_id, request)
    monkeypatch.setattr(db.messages, 'read_conversation', counting)
    steps = [lambda: _seed_plain(db, 's1', 1, start=300),
             lambda: (_append(db, 's1', 'user', _PROCESS, display_kind='process_complete',
                                        display_metadata={'display_text': 'Finished'}),
                      _append(db, 's1', 'assistant', 'Build passed.')),
             lambda: _seed_tools(db, 's1', 'late', 2),
             lambda: _append(db, 's1', 'assistant', 'Which one?\n- staging\n- production')]
    for step in steps:
        step()
        assert _everything(db, 's1', 'owned') == _everything(db, 's1', 'rebuilt')
        reads.clear()
    for step in (lambda: _seed_plain(db, 's1', 1, start=400), lambda: _seed_tools(db, 's1', 'again', 1)):
        step()
        extended = _everything(db, 's1', 'owned')
        assert reads == []
        assert extended == _everything(db, 's1', 'rebuilt')
        reads.clear()


def test_a_change_that_is_not_an_append_rebuilds_the_timeline_exactly(db, monkeypatch):
    _rich(db, 's1')
    _everything(db, 's1', 'owned')
    reads = []
    real = db.messages.read_conversation

    def counting(session_id, request=ConversationRequest()):
        reads.append(request.include_lineage)
        return real(session_id, request)
    monkeypatch.setattr(db.messages, 'read_conversation', counting)
    reused = conversation(db, 's1')[3]['message_uid']
    changes = [lambda: db.messages.set_reaction('s1', _timeline(db, 's1').entries[2]['row_id'], '👍', author='user'),
               lambda: _append(db, 's1', 'user', 'late question', message_uid=reused),
               lambda: db.messages.rewind_user_turn('s1', -1),
               lambda: _compact_in_place(db)]
    for change in changes:
        _seed_plain(db, 's1', 1, start=500)
        _everything(db, 's1', 'owned')
        reads.clear()
        change()
        rebuilt = _everything(db, 's1', 'owned')
        assert reads
        assert rebuilt == _everything(db, 's1', 'rebuilt')


def test_profiles_with_the_same_session_id_never_share_a_projection(tmp_path):
    stores = {}
    for profile in ('alpha', 'beta'):
        (tmp_path / profile).mkdir()
        stores[profile] = open_persistence(profile_scope(home=tmp_path / profile))
        seed_session(stores[profile], 's1', 'tui')
        _append(stores[profile], 's1', 'user', f'{profile} question')
    for profile, store in stores.items():
        assert _shape(_timeline(store, 's1', profile=str(tmp_path / profile)).entries) == [('user', f'{profile} question')]
        store.close()


@pytest.mark.asyncio
@pytest.mark.usefixtures('authority_cwd_in_tmp')
async def test_rpc_pages_resume_carries_the_newest_page_and_capability_is_advertised(tmp_path, monkeypatch):
    from gateway.session_controls import AuthorityConnection
    from gateway.session_local_recovery import transcript_target

    async def handle(event):
        return 'ok'
    store, db, authority, owner, ref = _owner(tmp_path, monkeypatch, handle)

    async def call(connection, method, **params):
        return await connection.dispatch({'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params})
    try:
        target = transcript_target(authority, ref)
        expected = _rich(db, target)
        described = await call(owner, 'runtime.describe')
        assert 'session-timeline-v1' in described['result']['capabilities']
        assert 'session-history-page-v1' not in described['result']['capabilities']
        resumed = (await call(owner, 'session.resume', session_id=ref.session_id, omit_messages=True,
                              timeline_limit=6))['result']
        pages = [resumed['timeline']]
        while pages[-1]['older'] is not None:
            reply = await call(owner, 'session.timeline', session_id=ref.session_id, before=pages[-1]['older'],
                               limit=6)
            assert 'result' in reply, reply
            pages.append(reply['result'])
        assert _shape(_flat(pages)) == expected
        latest = (await call(owner, 'session.timeline', session_id=ref.session_id))['result']
        assert len(latest['entries']) == 40 and latest['entries'][-1]['text'] == 'A20'
        for params in ({'limit': 0}, {'limit': 101}, {'before': 7}, {'message_limit': 5}):
            refused = await call(owner, 'session.timeline', session_id=ref.session_id, **params)
            assert refused['error']['data']['reason'] == 'invalid_params', refused
        refused = await call(owner, 'session.resume', session_id=ref.session_id, message_limit=5)
        assert refused['error']['data']['reason'] == 'invalid_params', refused
        stale = await call(owner, 'session.timeline', session_id=ref.session_id, before='tl1.Z29uZQ')
        assert stale['error']['data']['reason'] == 'cursor_stale', stale
        other = AuthorityConnection(authority, object(), {'user_id': 'someone-else'})
        refused = await call(other, 'session.timeline', session_id=ref.session_id)
        assert refused['error']['data']['reason'] == 'permission_denied', refused
        await other.close()
    finally:
        await owner.close()
        store.close_all_db_handles()
