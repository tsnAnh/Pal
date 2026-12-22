"""A reply reaches its chat when the adapter that received the message is retired before the turn ends.

Real GatewayRunner, SessionAuthority, FIFO drain, platform retirement and delivery ledger over SQLite;
the adapter and the turn body are stand-ins.
"""
import asyncio
import logging

import pytest

from gateway import delivery_ledger as dl
from gateway.config import GatewayConfig, Platform, PlatformConfig
from gateway.platforms.base import BasePlatformAdapter, SendResult
from gateway.platforms.event import MessageEvent
from gateway.run import GatewayRunner
from gateway.session_authority import admission_row, initialize_session_authority
from gateway.session_results import execution_result
from tests.fixtures.storage_holder import raw_holder
from tests.gateway.fixtures.storage_handles import storage_handle
from tests.waiting import async_wait_until

HELD = ('running', 'awaiting-approval')


class _SlackStandIn(BasePlatformAdapter):
    def __init__(self, sent):
        super().__init__(PlatformConfig(enabled=True), Platform.SLACK)
        self.sent, self.connected = sent, True

    async def connect(self, *, is_reconnect=False):
        return True

    async def disconnect(self):
        self.connected = False

    async def get_chat_info(self, chat_id):
        return {'id': chat_id}

    async def send_typing(self, chat_id, metadata=None):
        return None

    async def send(self, chat_id, content, reply_to=None, metadata=None):
        if not self.connected:
            return SendResult(success=False, error='Not connected')
        self.sent.append((self, content))
        return SendResult(success=True, message_id=str(len(self.sent)))


def _ledger():
    with raw_holder(storage_handle(dl._scope().profile_dir))._read_ctx() as conn:
        if conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'delivery_obligations'").fetchone() is None:
            return []
        return [dict(zip(('content', 'state'), row)) for row in
                conn.execute('SELECT content, state FROM delivery_obligations').fetchall()]


class _Gateway:
    async def start(self, monkeypatch):
        monkeypatch.setenv('SLACK_ALLOWED_USERS', 'user-a,user-b')
        self.sent, self.executed, self.finish = [], [], asyncio.Event()
        self.runner = GatewayRunner(GatewayConfig())
        self.runner._running = True
        self.authority = await initialize_session_authority(self.runner, profile_id='default', instance_id='owner')
        self.busy = set()
        monkeypatch.setattr(self.runner, '_snapshot_running_agents', lambda: dict.fromkeys(self.busy, object()))

        async def turn(event, source, quick_key, run_generation):
            self.executed.append(event.text)
            if event.text in HELD:
                self.busy.add(quick_key)
                await self.finish.wait()
                self.busy.discard(quick_key)
            reply = f'reply to {event.text}'
            execution_result.get()['result'] = {'final_response': reply, 'messages': []}
            return reply
        monkeypatch.setattr(self.runner, '_handle_message_with_agent', turn)
        self.connect()
        return self

    def connect(self):
        adapter = _SlackStandIn(self.sent)
        adapter.gateway_runner = self.runner
        self.runner._wire_adapter_handlers(adapter)
        self.runner.adapters = {Platform.SLACK: adapter}
        return adapter

    async def retire(self):
        await self.runner._retire_primary_platform(Platform.SLACK)

    async def say(self, text, who='user-a'):
        adapter = self.runner.adapters[Platform.SLACK]
        source = adapter.build_source(chat_id=f'dm-{who}', chat_type='dm', user_id=who)
        await asyncio.wait_for(adapter.handle_message(
            MessageEvent(text=text, source=source, message_id=text)), 10)

    async def hold_two_turns(self):
        await self.say('running')
        await self.say('awaiting-approval', 'user-b')
        await async_wait_until(lambda: len(self.busy) == 2, timeout=10, what='both held turns to start')

    def admissions(self):
        return [admission_row(row) for sid in list(self.authority.sessions)
                for row in self.authority.persistence.admissions.list(session_id=sid, pending_only=False)]

    async def queued(self, count):
        await async_wait_until(lambda: len(self.admissions()) == count, timeout=10, what='the rows to commit')

    async def turns_settled(self, count):
        await async_wait_until(lambda: len(self.executed) == count and all(
            row['status'] == 'terminal' for row in self.admissions()), timeout=20, what='the turns to settle')

    async def close(self):
        self.runner._running = False
        for task in list(getattr(self.runner, '_background_tasks', ())):
            task.cancel()
        await asyncio.to_thread(self.runner.session_store.close_all_db_handles)


@pytest.mark.parametrize('restarts', [1, 2])
@pytest.mark.asyncio
async def test_every_reply_goes_out_once_on_the_replacement_adapter(monkeypatch, caplog, restarts):
    gateway = await _Gateway().start(monkeypatch)
    try:
        await gateway.hold_two_turns()
        texts = [*HELD, 'queued-1', 'queued-2', 'queued-3']
        for text in texts[2:]:
            await gateway.say(text)
        await gateway.queued(len(texts))
        with caplog.at_level(logging.WARNING):
            for n in range(restarts):
                await gateway.retire()
                live = gateway.connect()
                texts.append(f'after-restart-{n}')
                await gateway.say(texts[-1])
                await gateway.queued(len(texts))
        gateway.finish.set()
        await gateway.turns_settled(len(texts))
        replies = sorted(f'reply to {text}' for text in texts)
        await async_wait_until(lambda: sorted((row['content'], row['state']) for row in _ledger())
                               == [(r, 'delivered') for r in replies], timeout=20, what='every reply to be delivered')
        assert sorted(content for _, content in gateway.sent) == replies, 'a reply was lost or sent twice'
        assert {adapter for adapter, _ in gateway.sent} == {live}
        assert 'still running' in caplog.text, 'the in-flight wait ended early without saying why'
    finally:
        await gateway.close()


@pytest.mark.asyncio
async def test_replies_owed_while_no_adapter_is_up_reach_the_next_one(monkeypatch, caplog):
    """The running turn's reply is refused and ledgered; the queued turn waits for an adapter."""
    monkeypatch.setattr(dl, '_RETRY_BACKOFF_SECONDS', (0.0, 0.0))
    gateway = await _Gateway().start(monkeypatch)
    try:
        await gateway.say('running')
        await async_wait_until(lambda: gateway.busy, timeout=10, what='the turn to start')
        await gateway.say('queued-1')
        await gateway.queued(2)
        await gateway.retire()
        with caplog.at_level(logging.WARNING):
            gateway.finish.set()
            await async_wait_until(lambda: [r['state'] for r in _ledger()] == ['failed']
                                   and 'waits for its platform adapter' in caplog.text,
                                   timeout=30, what='one refused reply and one turn held')
        assert 'Not connected' in caplog.text
        assert not gateway.sent and gateway.executed == ['running']
        gateway.connect()
        await gateway.turns_settled(2)
        await gateway.runner._redeliver_failed_obligations_for_platform(Platform.SLACK)
        await async_wait_until(lambda: [r['state'] for r in _ledger()] == ['delivered', 'delivered'],
                               timeout=30, what='both replies to be delivered')
        assert len(gateway.sent) == 2
        for text in ('running', 'queued-1'):
            assert sum(content.endswith(f'reply to {text}') for _, content in gateway.sent) == 1
    finally:
        await gateway.close()


@pytest.mark.asyncio
async def test_a_turn_claimed_as_its_adapter_goes_down_still_runs_and_replies(monkeypatch, caplog):
    gateway = await _Gateway().start(monkeypatch)
    try:
        execute = gateway.authority._execute_claimed

        async def retire_first(ref, live, row):
            await gateway.retire()
            return await execute(ref, live, row)
        monkeypatch.setattr(gateway.authority, '_execute_claimed', retire_first)
        with caplog.at_level(logging.WARNING):
            await gateway.say('plain')
            await async_wait_until(lambda: 'waits for its platform adapter' in caplog.text, timeout=10,
                                   what='the claimed turn to wait')
        assert not gateway.executed and not gateway.sent
        gateway.connect()
        await gateway.turns_settled(1)
        await async_wait_until(lambda: [c for _, c in gateway.sent] == ['reply to plain'], timeout=10,
                               what='the reply to be sent')
    finally:
        await gateway.close()
