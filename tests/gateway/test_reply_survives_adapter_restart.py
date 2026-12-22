"""A reply reaches its chat when the adapter that received the message is retired before the turn ends.

Real GatewayRunner, SessionAuthority, FIFO drain, platform retirement and delivery ledger over SQLite;
the adapter and the turn body are stand-ins. The multiplexed cases restart a secondary profile's bot
through platform reconcile, with the default profile's bot connected beside it.
"""
import asyncio
import logging
from pathlib import Path

import pytest

from gateway import delivery_ledger as dl
from gateway.config import GatewayConfig, Platform, PlatformConfig
from gateway.platforms.base import BasePlatformAdapter, SendResult
from gateway.platforms.event import MessageEvent
from gateway.run import GatewayRunner
from gateway.session_authority import admission_row, initialize_session_authority
from gateway.session_results import execution_result
from persistence_assembly import close_stores_under
from tests.fixtures.storage_holder import raw_holder
from tests.gateway.fixtures.storage_handles import storage_handle
from tests.waiting import async_wait_until

HELD = ('running', 'awaiting-approval')


class _SlackStandIn(BasePlatformAdapter):
    def __init__(self, sent, config=None, gate=None):
        super().__init__(config or PlatformConfig(enabled=True), Platform.SLACK)
        self.sent, self.connected, self.gate = sent, True, gate

    async def connect(self, *, is_reconnect=False):
        if self.gate is not None:
            await self.gate.wait()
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
        self.stand_in_turns(monkeypatch)
        self.connect()
        return self

    def stand_in_turns(self, monkeypatch):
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

    @property
    def adapter(self):
        return self.runner.adapters[Platform.SLACK]

    def connect(self):
        adapter = _SlackStandIn(self.sent)
        adapter.gateway_runner = self.runner
        self.runner._wire_adapter_handlers(adapter)
        self.runner.adapters = {Platform.SLACK: adapter}
        return adapter

    async def retire(self):
        await self.runner._retire_primary_platform(Platform.SLACK)

    async def say(self, text, who='user-a'):
        adapter = self.adapter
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


class _SecondaryGateway(_Gateway):
    """Profile ``alpha`` owns a second Slack bot on a multiplexed gateway."""

    async def start(self, monkeypatch, tmp_path):
        from agent.secret_scope import set_multiplex_active
        from gateway.run_runtime import initialize_gateway_runtime
        from gateway.runtime_ownership import process_ownership
        root = tmp_path / '.hermes'
        self.home = root / 'profiles' / 'alpha'
        self.home.mkdir(parents=True, mode=0o700)
        root.chmod(0o700)
        monkeypatch.setattr(Path, 'home', lambda: tmp_path)
        monkeypatch.setenv('HERMES_HOME', str(root))
        (root / 'config.yaml').write_text('gateway:\n  multiplex_profiles: true\n')
        (self.home / '.env').write_text(
            'SLACK_BOT_TOKEN=xoxb-alpha-stand-in\nSLACK_APP_TOKEN=xapp-alpha-stand-in\n'
            'SLACK_ALLOWED_USERS=user-a,user-b\n')
        self.revision = 0
        self.configure()
        self.homes = [('default', root), ('alpha', self.home)]
        process_ownership.reserve([home for _, home in self.homes])
        set_multiplex_active(True)
        config = GatewayConfig()
        config.multiplex_profiles = True
        config._runtime_profile_homes = tuple(self.homes)
        self.sent, self.executed, self.finish, self.busy = [], [], asyncio.Event(), set()
        self.connect_gate, self.built = None, []
        self.runner = GatewayRunner(config)
        self.runner._running = True
        self.runner._primary_profile_name = 'default'
        self.runner._served_profile_homes = {'alpha': self.home}
        await initialize_gateway_runtime(self.runner)
        self.authority = self.runner.session_authorities.for_home(self.home)
        self.stand_in_turns(monkeypatch)
        default_bot = _SlackStandIn(self.sent, PlatformConfig(enabled=True, token='xoxb-default-stand-in'))
        default_bot.gateway_runner = self.runner
        self.runner._wire_adapter_handlers(default_bot)
        self.runner.adapters = {Platform.SLACK: default_bot}

        async def build(platform, platform_config):
            adapter = _SlackStandIn(self.sent, platform_config, self.connect_gate)
            adapter.gateway_runner = self.runner
            self.built.append(adapter)
            return adapter
        monkeypatch.setattr(self.runner, '_create_adapter_off_loop_deps', build)
        await self.runner._start_one_profile_adapters('alpha', self.home, {})
        return self

    def configure(self):
        (self.home / 'config.yaml').write_text(
            f'platforms:\n  slack:\n    enabled: true\n    extra:\n      revision: {self.revision}\n')

    @property
    def adapter(self):
        return self.runner._profile_adapters['alpha'][Platform.SLACK]

    async def reconcile(self):
        self.revision += 1
        self.configure()
        receipt = await self.runner.reconcile_profile_platforms('alpha', reason='test')
        assert receipt['restarted'] == ['slack'], receipt
        return self.adapter

    async def close(self):
        from agent.secret_scope import set_multiplex_active
        from gateway.runtime_ownership import process_ownership
        await super().close()
        for authority in list(self.runner.session_authorities):
            close_stores_under(authority.persistence.scope.profile_dir)
        for _, home in self.homes:
            process_ownership.release(home)
        set_multiplex_active(False)


@pytest.mark.parametrize('restarts', [1, 2])
@pytest.mark.asyncio
async def test_reconciling_a_secondary_bot_sends_every_reply_once(monkeypatch, tmp_path, caplog, restarts):
    gateway = await _SecondaryGateway().start(monkeypatch, tmp_path)
    try:
        await gateway.hold_two_turns()
        texts = [*HELD, 'queued-1', 'queued-2', 'queued-3']
        for text in texts[2:]:
            await gateway.say(text)
        await gateway.queued(len(texts))
        with caplog.at_level(logging.WARNING):
            for n in range(restarts):
                live = await gateway.reconcile()
                texts.append(f'after-restart-{n}')
                await gateway.say(texts[-1])
                await gateway.queued(len(texts))
        assert len(gateway.built) == restarts + 1 and live is gateway.built[-1]
        gateway.finish.set()
        await gateway.turns_settled(len(texts))
        replies = sorted(f'reply to {text}' for text in texts)
        await async_wait_until(lambda: sorted((row['content'], row['state']) for row in _ledger())
                               == [(r, 'delivered') for r in replies], timeout=20, what='every reply to be delivered')
        assert sorted(content for _, content in gateway.sent) == replies, 'a reply was lost or sent twice'
        assert {adapter for adapter, _ in gateway.sent} == {live}
        assert 'still running' in caplog.text
    finally:
        await gateway.close()


@pytest.mark.asyncio
async def test_replies_finished_while_a_secondary_bot_reconnects_are_redelivered(monkeypatch, tmp_path, caplog):
    """The replacement's connect is held open, so turns finish with no ``alpha`` adapter published.
    Nothing here asks for redelivery: the gateway's own ledger timer has to do it."""
    monkeypatch.setattr(dl, '_RETRY_BACKOFF_SECONDS', (8.0, 8.0))
    gateway = await _SecondaryGateway().start(monkeypatch, tmp_path)
    try:
        await gateway.say('running')
        await async_wait_until(lambda: gateway.busy, timeout=10, what='the turn to start')
        await gateway.say('queued-1')
        await gateway.queued(2)
        gateway.connect_gate = asyncio.Event()
        restart = asyncio.create_task(gateway.reconcile())
        await async_wait_until(lambda: len(gateway.built) == 2, timeout=10, what='the replacement to connect')
        with caplog.at_level(logging.WARNING):
            gateway.finish.set()
            await async_wait_until(lambda: [r['state'] for r in _ledger()] == ['failed']
                                   and 'waits for its platform adapter' in caplog.text,
                                   timeout=20, what='one refused reply and one turn held')
        assert not gateway.sent and gateway.executed == ['running']
        gateway.connect_gate.set()
        live = await asyncio.wait_for(restart, 20)
        await gateway.turns_settled(2)
        await async_wait_until(lambda: [r['state'] for r in _ledger()] == ['delivered', 'delivered'],
                               timeout=40, what='both replies to be delivered')
        assert {adapter for adapter, _ in gateway.sent} == {live}
        assert len(gateway.sent) == 2
        for text in ('running', 'queued-1'):
            assert sum(content.endswith(f'reply to {text}') for _, content in gateway.sent) == 1
    finally:
        await gateway.close()
