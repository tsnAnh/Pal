"""A busy bare "yes" is ordinary busy input: a blocking approval is answered only through its owner decision."""
import asyncio

import pytest

from gateway.config import GatewayConfig, Platform, PlatformConfig
from gateway.platforms.base import SendResult
from gateway.platforms.event import MessageEvent
from gateway.run import GatewayRunner
from gateway.session_authority import SessionAuthority, initialize_session_authority
from tests.waiting import async_wait_until

CHAT = '15551234567@s.whatsapp.net'


class _RunningAgent:
    def __init__(self):
        self.interrupts = []

    def interrupt(self, *args):
        self.interrupts.append(args)


@pytest.mark.asyncio
@pytest.mark.parametrize('mode,interrupts', [('interrupt', [('yes',)]), ('queue', [])])
async def test_busy_plaintext_yes_follows_the_busy_mode_and_never_answers_a_blocking_approval(
        tmp_path, monkeypatch, mode, interrupts):
    from plugins.platforms.whatsapp.adapter import WhatsAppAdapter
    from tools.approval import _gateway_queues
    from tools.approval_gateway_wait import _ApprovalEntry
    monkeypatch.setenv('WHATSAPP_ALLOWED_USERS', '15551234567')
    # No drain: the admitted "yes" stays queued so the assertions see it.
    monkeypatch.setattr(SessionAuthority, '_schedule', lambda self, ref: None)
    runner = GatewayRunner(GatewayConfig(sessions_dir=tmp_path / 'sessions'))
    adapter = WhatsAppAdapter(PlatformConfig(enabled=True, extra={'session_path': str(tmp_path / 'wa')}))
    adapter.gateway_runner, runner.adapters = runner, {Platform.WHATSAPP: adapter}
    authority = await initialize_session_authority(runner, profile_id='default', instance_id='approval')
    runner._wire_adapter_handlers(adapter)
    sent = []

    async def send(chat_id, content, **_):
        sent.append(content)
        return SendResult(success=True, message_id='s')

    monkeypatch.setattr(adapter, 'send', send)
    monkeypatch.setattr(runner, '_effective_busy_input_mode', lambda source: mode)
    source = adapter.build_source(chat_id=CHAT, user_id=CHAT, chat_type='dm')
    key = runner._session_key_for_source(source)
    agent = _RunningAgent()
    runner._session_state(key).turn.agent = agent
    entry = _ApprovalEntry({'command': 'rm -rf build'})
    _gateway_queues.setdefault(key, []).append(entry)
    def admitted():
        return [row for sid in authority.sessions
                for row in authority.persistence.admissions.list(session_id=sid, pending_only=False)]

    try:
        handled = asyncio.ensure_future(runner._handle_message(MessageEvent(text='yes', source=source, message_id='y1')))
        rows = await async_wait_until(admitted, what='the bare "yes" admitted as busy input')
        handled.cancel()
        assert [row.payload['text'] for row in rows] == ['yes']
        assert not entry.event.is_set() and entry.result is None
        assert agent.interrupts == interrupts
    finally:
        _gateway_queues.pop(key, None)
        runner.session_store.close_all_db_handles()
