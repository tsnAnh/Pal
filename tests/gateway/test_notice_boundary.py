"""A notice stored as a user row with no reply after it never joins what a person types next."""
import asyncio
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from agent.micro_compaction import MicroCompactionMixin
from gateway.run import _build_gateway_agent_history
from gateway.session_cron import bind_owner, deliver_to_local_chat, unbind_owner
from persistence_assembly import close_stores_under
from run_agent import AIAgent
from session_rules.turns import repair_message_sequence
from tests.fixtures.storage_read import conversation, transcript_rows
from tests.fixtures.storage_seed import seed_messages
from tests.gateway.test_plugin_cards import _CARD, _ctx, _post, _serve
from tests.gateway.test_session_end_delegations import _local

TYPED = 'please book slot 4'


def _agent(persistence, session_id, sent):
    def model(**kwargs):
        sent.append([dict(message) for message in kwargs['messages']])
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content='booked', tool_calls=None), finish_reason='stop')],
            model='test/model', usage=None)

    with (patch('tools.schemas.get_tool_definitions', return_value=[]),
          patch('tools.schemas.check_toolset_requirements', return_value={}),
          patch('hermes_cli.config.load_config', return_value={}),
          patch('agent.model_metadata.fetch_model_metadata', return_value={}),
          patch('agent.process_bootstrap.OpenAI')):
        agent = AIAgent(api_key='test-key-1234567890', base_url='https://openrouter.ai/api/v1', quiet_mode=True,
                        skip_context_files=True, skip_memory=True)
    agent.client = MagicMock()
    agent.client.chat.completions.create.side_effect = model
    agent._cached_system_prompt = 'You are helpful.'
    agent._use_prompt_caching = False
    agent.compression_enabled = False
    agent.save_trajectories = False
    agent._fallback_chain = []
    agent._session_db = agent.persistence = persistence
    agent._session_db_created = True
    agent.session_id = session_id
    return agent


def _type(persistence, target, text, sent):
    history, _observed = _build_gateway_agent_history(conversation(persistence, target))
    with patch('agent.title_generator.maybe_auto_title', lambda *args, **kwargs: None):
        _agent(persistence, target, sent).run_conversation(text, conversation_history=history)


def _assert_kept_apart(persistence, target, notices):
    sent = []
    _type(persistence, target, TYPED, sent)
    first = sent[0][1:]
    assert first[-1] == {'role': 'user', 'content': TYPED}
    assert [m['role'] for m in first] == ['user', 'assistant', 'user']
    for notice in notices:
        assert notice in first[0]['content']
    rows = transcript_rows(persistence, target)
    assert [(m['role'], m['content']) for m in rows if m['role'] == 'user'] == [
        *(('user', notice) for notice in notices), ('user', TYPED)]
    assert all(m.get('display_kind') or (m.get('display_metadata') or {}).get('machine_turn') for m in rows[:len(notices)])
    assert not rows[len(notices)].get('display_kind')
    assert not (rows[len(notices)].get('display_metadata') or {}).get('machine_turn')
    _type(persistence, target, 'thanks', sent)
    assert sent[1][:len(sent[0])] == sent[0], 'history already sent must be sent again unchanged'


def _target(runner, authority, ref):
    return runner.session_store.lookup_by_session_key(authority.sessions[ref.session_id].route).session_id


@pytest.mark.asyncio
@pytest.mark.parametrize('kind', ['async_delegation', 'completion', 'watch_match', 'watch_disabled'])
async def test_unviewed_completion_note(tmp_path, monkeypatch, kind):
    from gateway.platforms.event import MessageEvent
    runner, authority, ref, _actor = await _local(tmp_path, monkeypatch)
    try:
        target, live = _target(runner, authority, ref), authority.sessions[ref.session_id]
        event = MessageEvent(text=f'[finished] RESULT_{kind}', source=live.source, internal=True, metadata={
            'gateway_session_key': live.route, 'gateway_session_id': target})
        await authority.admit_automation(runner._adapter_for_source(live.source), event, f'["{kind}","proc_1","e1"]')
        await authority._drain(ref)
        await asyncio.to_thread(_assert_kept_apart, authority.persistence, target, [f'[finished] RESULT_{kind}'])
    finally:
        close_stores_under(authority.persistence.scope.profile_dir)


@pytest.mark.asyncio
async def test_plugin_card(tmp_path, monkeypatch):
    from gateway.plugin_cards import model_line
    runner, authority, ref, _actor = await _local(tmp_path, monkeypatch)
    try:
        _serve(runner, monkeypatch)
        target, live = _target(runner, authority, ref), authority.sessions[ref.session_id]
        await _post(_ctx(), _CARD, session_key=live.route)
        await authority._drain(ref)
        await asyncio.to_thread(_assert_kept_apart, authority.persistence, target,
                                [model_line('cwplug', _CARD['id'])])
    finally:
        close_stores_under(authority.persistence.scope.profile_dir)


@pytest.mark.asyncio
async def test_unanswered_question_reminder(tmp_path, monkeypatch):
    """``clarify_queue._remind`` lands its reach offer through this call."""
    runner, authority, ref, _actor = await _local(tmp_path, monkeypatch)
    bind_owner(authority)
    try:
        target, body = _target(runner, authority, ref), 'Still waiting for your answer: which slot?'
        home = authority.persistence.scope.profile_dir
        assert await asyncio.to_thread(deliver_to_local_chat, home, ref.session_id, body) is None
        await authority._drain(ref)
        await asyncio.to_thread(_assert_kept_apart, authority.persistence, target, [body])
    finally:
        unbind_owner(authority)
        close_stores_under(authority.persistence.scope.profile_dir)


@pytest.mark.asyncio
async def test_initiative_round_notice_left_without_a_reply(tmp_path, monkeypatch):
    from gateway.run_notifications import _mark_internal_notification
    runner, authority, ref, _actor = await _local(tmp_path, monkeypatch)
    try:
        target = _target(runner, authority, ref)
        notice = _mark_internal_notification('[Initiative notice. The made-up build finished.]')
        seed_messages(authority.persistence, target,
                      {'role': 'user', 'content': notice, 'display_kind': 'internal_notification'})
        await asyncio.to_thread(_assert_kept_apart, authority.persistence, target, [notice])
    finally:
        close_stores_under(authority.persistence.scope.profile_dir)


def test_two_typed_messages_back_to_back_still_join():
    messages = [{'role': 'user', 'content': 'first'}, {'role': 'user', 'content': TYPED}]
    assert repair_message_sequence(None, messages) == 1
    assert [m['content'] for m in messages] == [f'first\n\n{TYPED}']


@pytest.mark.parametrize('notice_first', [True, False], ids=['notice-then-typed', 'typed-then-notice'])
def test_micro_compaction_keeps_a_notice_apart(notice_first):
    rows = [{'role': 'user', 'content': 'RESULT', 'display_kind': 'internal_notification'},
            {'role': 'user', 'content': TYPED}]
    rows = rows if notice_first else rows[::-1]
    expected = [row['content'] for row in rows]
    merged = MicroCompactionMixin._merge_adjacent_user_turns(SimpleNamespace(), rows)
    assert [m['content'] for m in merged] == expected


@pytest.mark.parametrize('held', ['internal', 'typed'])
def test_a_pending_slot_never_joins_a_notice_and_typed_words(held):
    from gateway.platforms.base import BasePlatformAdapter
    from gateway.platforms.event import MessageEvent
    from gateway.run_inbound import GatewayInboundMixin
    notice, typed = MessageEvent(text='RESULT', internal=True), MessageEvent(text=TYPED)
    first, second = (notice, typed) if held == 'internal' else (typed, notice)
    adapter, queued = SimpleNamespace(_pending_messages={'key': first}), []
    runner = SimpleNamespace(_delivery_adapter_for=lambda _source: adapter,
                             _enqueue_fifo=lambda _key, event, _adapter: queued.append(event))
    GatewayInboundMixin._hm_merge_pending_for_source(runner, None, 'key', second, merge_text=True)
    assert (adapter._pending_messages['key'].text, [event.text for event in queued]) == (first.text, [second.text])
    assert not BasePlatformAdapter._can_merge_text_debounce_events(adapter, first, second)


@pytest.mark.asyncio
async def test_typed_words_arriving_behind_a_pending_notice_wait_their_own_turn():
    from gateway.platforms.event import MessageEvent
    from gateway.session import build_session_key
    from tests.gateway.test_queue_consumption import _StubAdapter
    adapter = _StubAdapter()
    source = adapter.build_source(chat_id='123', chat_type='dm', user_id='u1')
    notice, typed = MessageEvent(text='RESULT', internal=True, source=source), MessageEvent(text=TYPED, source=source)
    key = build_session_key(source)
    adapter._active_sessions[key], adapter._pending_messages[key] = asyncio.Event(), notice
    adapter._message_handler = MagicMock()
    await adapter.handle_message(typed)
    assert adapter._pending_messages[key].text == 'RESULT'
    assert adapter.get_pending_message(key).text == 'RESULT'
    await adapter._flush_text_debounce_now(key)
    assert adapter.get_pending_message(key).text == TYPED


def _goal_continuation(source):
    from gateway.run_goals import GatewayGoalsMixin
    return GatewayGoalsMixin._synthetic_prompt_event(source, '[Continuing toward your standing goal]\nGoal: ship it')


@pytest.mark.asyncio
async def test_goal_continuation_left_without_a_reply(tmp_path, monkeypatch):
    from gateway.response_filters import display_kind_for_event, display_metadata_for_event
    from gateway.run_turn_persistence import GatewayTurnPersistenceMixin
    runner, authority, ref, _actor = await _local(tmp_path, monkeypatch)
    try:
        target, live = _target(runner, authority, ref), authority.sessions[ref.session_id]
        event = _goal_continuation(live.source)
        prepared = SimpleNamespace(persist_user_message=None, message_text=event.text, persist_user_timestamp=None,
                                   persist_user_display_kind=display_kind_for_event(event), persistence_owner=None)
        row = GatewayTurnPersistenceMixin._hmwa_user_transcript_entry(event, prepared, 1.0)
        assert display_metadata_for_event(event) == {'machine_turn': True}
        assert 'display_kind' not in row
        seed_messages(authority.persistence, target, row)
        await asyncio.to_thread(_assert_kept_apart, authority.persistence, target, [event.text])
    finally:
        close_stores_under(authority.persistence.scope.profile_dir)


@pytest.mark.parametrize('scheduled', [False, True], ids=['goal-continuation', 'heartbeat'])
@pytest.mark.parametrize('held', ['machine', 'typed'])
def test_a_pending_slot_never_joins_a_goal_wake_and_typed_words(held, scheduled):
    from gateway.platforms.event import MessageEvent
    from gateway.run_inbound import GatewayInboundMixin
    from tests.gateway.test_queue_consumption import _StubAdapter
    source = _StubAdapter().build_source(chat_id='123', chat_type='dm', user_id='u1')
    wake, typed = _goal_continuation(source), MessageEvent(text=TYPED, source=source)
    if scheduled:
        wake._heartbeat_session_id = 'made-up-session'
    first, second = (wake, typed) if held == 'machine' else (typed, wake)
    adapter, queued = SimpleNamespace(_pending_messages={'key': first}), []
    runner = SimpleNamespace(_delivery_adapter_for=lambda _source: adapter,
                             _enqueue_fifo=lambda _key, event, _adapter: queued.append(event))
    GatewayInboundMixin._hm_merge_pending_for_source(runner, source, 'key', second, merge_text=True)
    assert (adapter._pending_messages['key'].text, [event.text for event in queued]) == (first.text, [second.text])
    assert not first.same_burst_sender(second)


@pytest.mark.asyncio
async def test_typed_words_arriving_behind_a_pending_goal_continuation_wait_their_own_turn():
    from gateway.platforms.event import MessageEvent
    from gateway.session import build_session_key
    from tests.gateway.test_queue_consumption import _StubAdapter
    adapter = _StubAdapter()
    source = adapter.build_source(chat_id='123', chat_type='dm', user_id='u1')
    wake, typed = _goal_continuation(source), MessageEvent(text=TYPED, source=source)
    key = build_session_key(source)
    adapter._active_sessions[key], adapter._pending_messages[key] = asyncio.Event(), wake
    adapter._message_handler = MagicMock()
    adapter._busy_text_mode = 'queue'
    await adapter.handle_message(typed)
    await adapter._flush_text_debounce_now(key)
    assert adapter.get_pending_message(key).text == wake.text
    await adapter._flush_text_debounce_now(key)
    assert adapter.get_pending_message(key).text == TYPED


def test_two_typed_events_in_one_burst_still_merge():
    from gateway.platforms.event import MessageEvent
    from tests.gateway.test_queue_consumption import _StubAdapter
    source = _StubAdapter().build_source(chat_id='123', chat_type='dm', user_id='u1')
    assert MessageEvent(text='first', source=source).same_burst_sender(MessageEvent(text=TYPED, source=source))


@pytest.mark.asyncio
async def test_goal_continuation_keeps_its_marker_through_native_admission(tmp_path):
    from gateway.config import GatewayConfig, Platform, PlatformConfig
    from gateway.response_filters import persisted_user_metadata_for_event
    from gateway.run import GatewayRunner
    from gateway.session_authority import initialize_session_authority
    from gateway.session_envelope import restore_native
    from plugins.platforms.a2a.adapter import A2AAdapter
    runner = GatewayRunner(GatewayConfig(sessions_dir=tmp_path / 'sessions'))
    adapter = A2AAdapter(PlatformConfig(enabled=True))
    adapter.gateway_runner, runner.adapters = runner, {Platform('a2a'): adapter}
    authority = await initialize_session_authority(runner, profile_id='default', instance_id='notice')
    runner._wire_adapter_handlers(adapter)
    try:
        source = adapter.build_source(chat_id='peer-1', user_id='peer-1', chat_type='dm')
        receipt = await authority.admit_native(_goal_continuation(source))
        row, = authority.persistence.admissions.list(session_id=receipt.ref.session_id, pending_only=False)
        restored = restore_native(row.payload)
        assert restored.machine_turn is True
        assert persisted_user_metadata_for_event(restored)['machine_turn'] is True
    finally:
        close_stores_under(authority.persistence.scope.profile_dir)
