"""A turn the TUI, desktop or CLI wrote itself, left unanswered, never joins what a person types next."""
import queue
import threading
import time
from types import SimpleNamespace

import pytest

from agent.completion_notices.rendering import MachineInput
from hermes_cli.cli_chat_turn_mixin import CLIChatTurnMixin
from hermes_cli.cli_process_notifications import CLIProcessNotificationsMixin
from persistence_assembly import open_persistence, profile_scope
from terminal_backends.process_registry import process_registry
from tests.fixtures.storage_read import transcript_rows
from tests.fixtures.storage_seed import seed_session
from tests.gateway.test_notice_boundary import TYPED, _agent, _type
from tui_gateway import server

NOTICE = '[IMPORTANT: made-up build RESULT]'


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    store = open_persistence(profile_scope(home=tmp_path))
    yield store
    store.close()


def _wait(done):
    deadline = time.monotonic() + 30
    while not done():
        assert time.monotonic() < deadline, 'the turn never finished'
        time.sleep(0.02)


def _capture_saved_at_call(agent, db, session_id):
    saved = []
    reply = agent.client.chat.completions.create.side_effect

    def model(**kwargs):
        saved.extend(transcript_rows(db, session_id))
        return reply(**kwargs)
    agent.client.chat.completions.create.side_effect = model
    return saved


def _assert_unanswered_row_stays_apart(db, row, *, content=NOTICE):
    seed_session(db, 'left-unanswered', 'tui')
    db.messages.append_batch('left-unanswered', [_as_new(row)])
    sent = []
    _type(db, 'left-unanswered', TYPED, sent)
    assert sent[0][-1] == {'role': 'user', 'content': TYPED}
    assert [m['role'] for m in sent[0][1:]] == ['user', 'assistant', 'user']
    assert content in sent[0][1]['content']
    assert [m['content'] for m in transcript_rows(db, 'left-unanswered') if m['role'] == 'user'] == [
        row['content'], TYPED]


def _as_new(row):
    from persistence.conversation.messages import NewMessage
    return NewMessage.from_live({key: row[key] for key in ('role', 'content', 'display_kind', 'display_metadata')
                                 if row.get(key)})


def _tui(db, monkeypatch, sent):
    seed_session(db, 'tui-session', 'tui')
    agent = _agent(db, 'tui-session', sent)
    session = {'agent': agent, 'session_key': 'tui-session', 'history': [], 'history_lock': threading.RLock(),
               'history_version': 0, 'running': False, 'attached_images': [], 'image_counter': 0, 'cols': 80,
               'slash_worker': None, 'show_reasoning': False, 'tool_progress_mode': 'all'}
    monkeypatch.setattr(server, '_emit', lambda *args, **kwargs: None)
    monkeypatch.setattr(server, 'make_stream_renderer', lambda _cols: None)
    monkeypatch.setattr(server, '_ensure_session_db_row', lambda _session: True)
    monkeypatch.setattr('agent.title_generator.maybe_auto_title', lambda *args, **kwargs: None)
    return agent, session


def _watch(kind):
    def produce(session):
        server._notif_dispatch_event('ui', session, {'type': kind, 'session_id': 'proc_1'}, NOTICE)
    return produce


def _kanban(session):
    session['_kanban_pending'] = [NOTICE]
    server._notif_poll_kanban_scoped('ui', session)


def _loop_wakeup(session):
    session['running'] = True
    assert server._run_prompt_submit('__loop__1', 'ui', session, NOTICE, synthetic_turn=True)


@pytest.mark.parametrize('produce, painted_as', [
    (_watch('watch_match'), 'internal_notification'), (_watch('watch_disabled'), 'internal_notification'),
    (_kanban, 'internal_notification'), (_loop_wakeup, None)],
                         ids=['watch_match', 'watch_disabled', 'kanban', 'loop-wakeup'])
def test_tui_machine_turn(db, monkeypatch, produce, painted_as):
    monkeypatch.setattr(server, '_collect_kanban_notifications', lambda _session: [])
    agent, session = _tui(db, monkeypatch, [])
    saved = _capture_saved_at_call(agent, db, 'tui-session')
    produce(session)
    _wait(lambda: saved and not session['running'])
    [row] = [m for m in saved if m['role'] == 'user']
    assert row['content'] == NOTICE
    assert row.get('display_kind') == painted_as
    _assert_unanswered_row_stays_apart(db, row)


class _Cli(CLIProcessNotificationsMixin, CLIChatTurnMixin):
    def __init__(self):
        self.session_id = 'cli-session'
        self._session_db = None
        self._pending_input = queue.Queue()
        self.conversation_history = []


def _run_cli_turn(db, cli, message):
    seed_session(db, 'cli-session', 'cli')
    sent = []
    agent = _agent(db, 'cli-session', sent)
    saved = _capture_saved_at_call(agent, db, 'cli-session')
    cli._chat_stage_user_message(agent, message)
    agent.run_conversation(str(message), conversation_history=cli.conversation_history[:-1])
    [row] = [m for m in saved if m['role'] == 'user']
    return row


@pytest.mark.parametrize('kind', ['watch_match', 'watch_disabled'])
def test_cli_watch_notice(db, monkeypatch, kind):
    event = {'type': kind, 'session_id': 'proc_1'}
    monkeypatch.setattr(process_registry, 'drain_notifications', lambda **_kwargs: [(event, NOTICE)])
    monkeypatch.setattr('agent.subagents.background.claim_event_delivery', lambda *args: 'claimed')
    monkeypatch.setattr('agent.subagents.background.complete_event_delivery', lambda *args: None)
    cli = _Cli()
    cli._drain_process_notifications('cli-idle')
    message = cli._pending_input.get_nowait()
    _assert_unanswered_row_stays_apart(db, _run_cli_turn(db, cli, message))


def test_cli_plugin_message(db):
    from hermes_cli.plugins_injection import inject_plugin_message
    cli = _Cli()
    ctx = SimpleNamespace(_manager=SimpleNamespace(_cli_ref=cli))
    assert inject_plugin_message(ctx, NOTICE, 'user', session_key=None, origin=None)
    _assert_unanswered_row_stays_apart(db, _run_cli_turn(db, cli, cli._pending_input.get_nowait()))


def test_gateway_attached_cli_sends_and_commits_the_marker():
    from gateway.response_filters import persisted_user_metadata_for_event
    from gateway.session_display import admit_display, display_turn_scope, submit_display_fields
    from hermes_cli.gateway_agent import GatewayAgent
    agent = object.__new__(GatewayAgent)
    agent.session_id, agent._finite, agent.clarify_callback = 'cli-session', False, None
    agent._turn_route = agent._turn_reasoning = agent._moa_preset = None
    agent._state = lambda: SimpleNamespace(info={})
    agent._pending_cli_user_message = {'role': 'user', 'content': NOTICE,
                                       'display_metadata': {'machine_turn': True}}
    params = agent._submit_params(NOTICE, None, None)
    committed = admit_display(submit_display_fields(params))['display_v1']
    event = SimpleNamespace(message_id='admission-1', metadata={}, internal=False)
    with display_turn_scope('admission-1', committed):
        assert persisted_user_metadata_for_event(event)['machine_turn'] is True


def test_cli_interrupt_requeue_keeps_a_queued_notice_out_of_typed_text(monkeypatch):
    from agent.completion_notices.rendering import MachineInput
    monkeypatch.setattr('hermes_cli.cli_chat_turn_mixin.deliver_leftover_steer', lambda *args: None)
    cli = _Cli()
    cli.agent, cli._interrupt_queue = None, queue.Queue()
    cli._interrupt_queue.put(MachineInput(NOTICE))
    for name in ('_chat_print_reasoning_box', '_chat_print_response_panel', '_chat_note_unsaved',
                 '_emit_focus_recovery_line', '_sync_program_status', '_ring_bell'):
        setattr(cli, name, lambda *args, **kwargs: None)
    cli._chat_resolve_interrupt = lambda *args: (TYPED, False)
    turn = SimpleNamespace(result={'final_response': 'ok', 'completed': True}, mute_notification_reply=False)
    cli._chat_render_turn(turn, None, None)
    queued = [cli._pending_input.get_nowait() for _ in range(cli._pending_input.qsize())]
    assert [(type(item), item) for item in queued] == [(MachineInput, NOTICE), (str, TYPED)]


RESUME = SimpleNamespace(output='Goal resumed.', prompt=NOTICE, kickoff=False, error=False)


def _goal(monkeypatch, result):
    monkeypatch.setattr('hermes_cli.goal_command.dispatch_goal_command', lambda *args, **kwargs: result)


class _CommandsCli(_Cli):
    def __init__(self):
        super().__init__()
        self._session_manager = lambda *_args: object()
        self._get_goal_manager = object


@pytest.mark.parametrize('handler', ['_handle_goal_command', '_handle_learn_command', '_handle_plan_command'])
def test_cli_prompt_it_wrote_itself_is_a_machine_turn(db, monkeypatch, handler):
    from hermes_cli.cli_commands_mixin import CLICommandsMixin
    monkeypatch.setattr('cli._cli_visible_print', lambda *args, **kwargs: None)
    monkeypatch.setattr('hermes_cli.gateway_automation.dispatch_goal_command', lambda *args, **kwargs: RESUME)
    cli = type('Cli', (CLICommandsMixin, _CommandsCli), {})()
    getattr(cli, handler)('/goal resume' if handler == '_handle_goal_command' else '/learn')
    message = cli._pending_input.get_nowait()
    assert isinstance(message, MachineInput)
    row = _run_cli_turn(db, cli, message)
    assert row['content'] == str(message)
    _assert_unanswered_row_stays_apart(db, row, content=str(message).strip())


def test_cli_goal_kickoff_is_what_the_person_typed(monkeypatch):
    from hermes_cli.cli_commands_mixin import CLICommandsMixin
    monkeypatch.setattr('hermes_cli.gateway_automation.dispatch_goal_command',
                        lambda *args, **kwargs: SimpleNamespace(output='Goal set.', prompt='ship the beta', kickoff=True))
    cli = type('Cli', (CLICommandsMixin, _CommandsCli), {})()
    cli._handle_goal_command('/goal ship the beta')
    message = cli._pending_input.get_nowait()
    assert message == 'ship the beta' and not isinstance(message, MachineInput)


def _dispatch_goal_resume(monkeypatch, session, arg='resume'):
    _goal(monkeypatch, RESUME)
    monkeypatch.setattr('hermes_cli.goal_command.resume_token', lambda _state, _prompt: 'token')
    server._sessions['ui'] = session
    reply = server.handle_request({'id': '1', 'method': 'command.dispatch',
                                   'params': {'session_id': 'ui', 'name': 'goal', 'arg': arg}})
    assert reply['result']['type'] == 'send'
    return reply['result']['message']


def test_tui_goal_resume_submitted_by_the_client_is_a_machine_turn(db, monkeypatch):
    agent, session = _tui(db, monkeypatch, [])
    saved = _capture_saved_at_call(agent, db, 'tui-session')
    message = _dispatch_goal_resume(monkeypatch, session)
    reply = server.handle_request({'id': '2', 'method': 'prompt.submit',
                                   'params': {'session_id': 'ui', 'text': message}})
    assert reply['result']['status'] == 'streaming'
    _wait(lambda: saved and not session['running'])
    [row] = [m for m in saved if m['role'] == 'user']
    _assert_unanswered_row_stays_apart(db, row)


def test_tui_goal_resume_queued_behind_a_running_turn_stays_a_machine_turn(db, monkeypatch):
    _agent_unused, session = _tui(db, monkeypatch, [])
    monkeypatch.setattr(server, '_load_busy_input_mode', lambda: 'interrupt')
    monkeypatch.setattr(server, '_interrupt_busy_session', lambda *a, **k: None)
    session['running'] = True
    message = _dispatch_goal_resume(monkeypatch, session)
    reply = server.handle_request({'id': '2', 'method': 'prompt.submit',
                                   'params': {'session_id': 'ui', 'text': message}})
    assert reply['result']['status'] == 'queued'
    assert session['queued_prompt']['synthetic_turn'] is True
    row = session['queued_prompt']['_submit_user_row']
    assert (row.get('display_metadata') or {}).get('machine_turn') or row.get('display_kind')


def test_tui_typed_text_after_a_goal_resume_is_still_a_typed_turn(db, monkeypatch):
    agent, session = _tui(db, monkeypatch, [])
    saved = _capture_saved_at_call(agent, db, 'tui-session')
    _dispatch_goal_resume(monkeypatch, session)
    server.handle_request({'id': '2', 'method': 'prompt.submit', 'params': {'session_id': 'ui', 'text': TYPED}})
    _wait(lambda: saved and not session['running'])
    [row] = [m for m in saved if m['role'] == 'user']
    assert row['content'] == TYPED
    assert not (row.get('display_metadata') or {}).get('machine_turn')


@pytest.mark.parametrize('name', ['plan', 'learn'])
def test_tui_plan_and_learn_prompts_submitted_by_the_client_are_machine_turns(db, monkeypatch, name):
    agent, session = _tui(db, monkeypatch, [])
    saved = _capture_saved_at_call(agent, db, 'tui-session')
    server._sessions['ui'] = session
    reply = server.handle_request({'id': '1', 'method': 'command.dispatch',
                                   'params': {'session_id': 'ui', 'name': name, 'arg': 'the beta'}})
    message = reply['result']['message']
    server.handle_request({'id': '2', 'method': 'prompt.submit', 'params': {'session_id': 'ui', 'text': message}})
    _wait(lambda: saved and not session['running'])
    [row] = [m for m in saved if m['role'] == 'user']
    _assert_unanswered_row_stays_apart(db, row, content=message.strip())


def test_cli_blocker_recheck_turn_is_a_machine_turn(db, monkeypatch):
    from hermes_cli.cli_loops_mixin import CLILoopsMixin
    monkeypatch.setattr('hermes_cli.cli_loops_mixin._print_decision_message', lambda decision: None)
    manager = SimpleNamespace(session_id='cli-session', state=SimpleNamespace(
                                  status='active', next_blocker_check_at=0.0, created_at=1.0, round=1, goal='ship the beta'), blocker_check_due=lambda: True,
                              start_blocker_verify=lambda: {'should_continue': True, 'continuation_prompt': NOTICE})
    cli = type('Cli', (CLILoopsMixin, _Cli), {'_get_goal_manager': lambda self: manager})()
    cli._maybe_resume_parked_goal()
    message = cli._pending_input.get_nowait()
    assert isinstance(message, MachineInput)
    _assert_unanswered_row_stays_apart(db, _run_cli_turn(db, cli, message))
