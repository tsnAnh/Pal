import asyncio
import contextlib
from pathlib import Path

import pytest

from persistence_assembly import close_stores_under
from tests.gateway.device_tools_harness import (
    HELLO,
    FakePhone,
    call_iphone,
    contacts_answer,
    device_id_for,
)
from tests.gateway.test_session_authorities_multiplex import _reserve_homes, _runner
from tests.waiting import async_wait_until

CAPABILITIES = ['session:create', 'session:read', 'session:submit', 'session:control', 'session:approve',
                'session:respond']


class SharedPhone(FakePhone):
    def __init__(self, loop, responder=None):
        super().__init__(loop, responder)
        self.enrolled: set[str] = set()

    def write(self, frame: dict) -> bool:
        self.frames.append(frame)
        if frame['params']['type'] == 'device.tool.request' and self.responder is not None:
            payload = frame['params']['payload']
            answer = self.responder(payload)
            if answer is not None:
                profile = payload['profile'] if payload['profile'] in self.enrolled else None
                asyncio.run_coroutine_threadsafe(self.answer(payload['request_id'], answer, profile), self.loop)
        return True

    async def answer(self, request_id: str, answer: dict, profile: str | None) -> dict:
        extra = {} if profile is None else {'profile': profile}
        return await self.call('device.tool.respond', {'request_id': request_id, **answer, **extra})

    async def enroll(self, profile: str | None = None, label: str = 'iPhone') -> dict:
        extra = {} if profile is None else {'profile': profile}
        reply = await self.call('client.hello', {**HELLO, 'label': label, 'device_id': device_id_for(label),
                                                 'accepts_offers': False, **extra})
        if 'result' in reply and profile is not None:
            self.enrolled.add(profile)
        return reply


@contextlib.asynccontextmanager
async def served_profiles(tmp_path, monkeypatch):
    from gateway.run_runtime import initialize_gateway_runtime
    from gateway.runtime_ownership import process_ownership
    root, homes = _reserve_homes(tmp_path, monkeypatch)
    process_ownership.reserve([home for _, home in homes])
    runner = None
    try:
        runner = _runner(root, homes)
        await initialize_gateway_runtime(runner)
        yield runner.session_authorities, {name: home for name, home in homes}
    finally:
        for authority in list(getattr(runner, 'session_authorities', None) or []):
            close_stores_under(authority.persistence.scope.profile_dir)
        for _, home in homes:
            process_ownership.release(Path(home))


def open_host(registry, *, scope: str = 'host', responder=contacts_answer) -> SharedPhone:
    from gateway.session_controls import AuthorityConnection
    launch = registry.launch
    identity = {'user_id': 'uid:owner', 'provider': 'local', 'profile_id': launch.profile_id,
                'instance_id': launch.instance_id, 'capabilities': CAPABILITIES, 'profile_scope': scope}
    phone = SharedPhone(asyncio.get_running_loop(), responder)
    phone.connection = AuthorityConnection(launch, phone, identity, operator=True)
    return phone


async def allow(phone: SharedPhone, connector: str, profile: str | None = None) -> None:
    extra = {} if profile is None else {'profile': profile}
    reply = await phone.call('device_connectors.set', {'id': connector, 'state': 'allowed', **extra})
    assert 'result' in reply, reply


def hosts_of(registry) -> dict[str, list]:
    return {registry.profile_name(a) or 'default': list(a.events.values()) for a in registry}


@pytest.mark.asyncio
async def test_one_connection_hosts_every_authorised_profile_and_each_tool_call_returns_to_its_own_bot(
        tmp_path, monkeypatch):
    async with served_profiles(tmp_path, monkeypatch) as (registry, homes):
        alpha, beta = registry.for_home(homes['alpha']), registry.for_home(homes['beta'])
        phone = open_host(registry)
        for profile in (None, 'alpha', 'beta'):
            reply = await phone.enroll(profile)
            assert reply['result']['recorded'] is True, reply
            await allow(phone, 'contacts', profile)
        assert all(phone in transports for transports in hosts_of(registry).values())
        for authority, name in ((registry.launch, 'default'), (alpha, 'alpha'), (beta, 'beta')):
            result = await call_iphone(authority, 'contacts.search', {'query': 'Sam'})
            assert result['success'] is True and result['data']['contacts'][0]['id'] == 'c1', result
            assert phone.requests()[-1]['profile'] == name
        assert [r['profile'] for r in phone.requests()] == ['default', 'alpha', 'beta']
        await phone.connection.close()


@pytest.mark.asyncio
async def test_a_profile_the_grant_does_not_reach_is_refused_and_gets_no_tool_routing(tmp_path, monkeypatch):
    async with served_profiles(tmp_path, monkeypatch) as (registry, homes):
        alpha = registry.for_home(homes['alpha'])
        bound = open_host(registry, scope='profile')
        assert (await bound.enroll(None))['result']['recorded'] is True
        refused = await bound.enroll('alpha')
        assert refused['error']['message'] == 'profile_mismatch', refused
        assert bound not in alpha.events.values() and bound.enrolled == set()
        result = await call_iphone(alpha, 'contacts.search', {'query': 'Sam'})
        assert result['code'] == 'connector_off'
        ghost = open_host(registry)
        await ghost.enroll(None)
        unserved = await ghost.enroll('ghost')
        assert unserved['error']['message'] == 'profile_mismatch', unserved
        assert all(ghost not in transports for name, transports in hosts_of(registry).items() if name != 'default')
        await bound.connection.close()
        await ghost.connection.close()


@pytest.mark.asyncio
async def test_a_tool_answer_settles_only_for_the_profile_that_asked(tmp_path, monkeypatch):
    async with served_profiles(tmp_path, monkeypatch) as (registry, homes):
        alpha = registry.for_home(homes['alpha'])
        phone = open_host(registry, responder=lambda payload: None)
        for profile in (None, 'alpha', 'beta'):
            await phone.enroll(profile)
        await allow(phone, 'contacts', 'alpha')
        call = asyncio.create_task(call_iphone(alpha, 'contacts.search', {'query': 'Sam'}))
        await async_wait_until(lambda: phone.requests(), timeout=10, what='the request reaches the shared socket')
        request_id = phone.requests()[0]['request_id']
        answer = {'ok': True, 'result': contacts_answer({})['result']}
        for wrong in (None, 'beta'):
            extra = {} if wrong is None else {'profile': wrong}
            reply = await phone.call('device.tool.respond', {'request_id': request_id, **answer, **extra})
            assert reply['result'] == {'recorded': False}, reply
        assert not call.done()
        right = await phone.call('device.tool.respond', {'request_id': request_id, **answer, 'profile': 'alpha'})
        assert right['result'] == {'recorded': True}
        assert (await call)['success'] is True
        await phone.connection.close()


@pytest.mark.asyncio
async def test_connector_state_follows_the_profile_it_is_set_for(tmp_path, monkeypatch):
    from gateway import device_connectors
    from tui_gateway.contracts.canonical_device import DeviceConnectorId
    async with served_profiles(tmp_path, monkeypatch) as (registry, homes):
        phone = open_host(registry)
        for profile in (None, 'alpha', 'beta'):
            await phone.enroll(profile)
        await allow(phone, 'contacts', 'alpha')
        device_id = device_id_for('iPhone')

        def state(name: str) -> str:
            statuses = device_connectors.statuses(homes[name], device_id)
            return next(s.state.value for s in statuses if s.connector.value == DeviceConnectorId.CONTACTS.value)

        listed = await phone.call('device_connectors.list', {'profile': 'beta'})
        assert next(c['state'] for c in listed['result']['connectors'] if c['id'] == 'contacts') == 'ask'
        assert [state(name) for name in ('alpha', 'beta', 'default')] == ['allowed', 'ask', 'ask']
        await phone.connection.close()


@pytest.mark.asyncio
async def test_dropping_the_socket_unregisters_every_profile_and_settles_what_was_in_flight(tmp_path, monkeypatch):
    async with served_profiles(tmp_path, monkeypatch) as (registry, homes):
        beta = registry.for_home(homes['beta'])
        phone = open_host(registry, responder=lambda payload: None)
        for profile in (None, 'alpha', 'beta'):
            await phone.enroll(profile)
        await allow(phone, 'contacts', 'beta')
        call = asyncio.create_task(call_iphone(beta, 'contacts.search', {'query': 'Sam'}))
        await async_wait_until(lambda: phone.requests(), timeout=10, what='the request reaches the shared socket')
        await phone.connection.close()
        result = await call
        assert result['code'] == 'disconnected', result
        assert all(phone not in transports for transports in hosts_of(registry).values())
        again = await call_iphone(beta, 'contacts.search', {'query': 'Sam'})
        assert again['code'] == 'phone_offline'


@pytest.mark.asyncio
async def test_a_host_per_profile_keeps_working_beside_the_shared_one(tmp_path, monkeypatch):
    from gateway.session_controls import AuthorityConnection
    async with served_profiles(tmp_path, monkeypatch) as (registry, homes):
        alpha, beta = registry.for_home(homes['alpha']), registry.for_home(homes['beta'])
        shared = open_host(registry)
        for profile in (None, 'alpha'):
            await shared.enroll(profile)
        legacy = SharedPhone(asyncio.get_running_loop(), contacts_answer)
        identity = {'user_id': 'uid:owner', 'provider': 'local', 'profile_id': beta.profile_id,
                    'instance_id': beta.instance_id, 'capabilities': CAPABILITIES, 'profile_scope': 'profile'}
        legacy.connection = AuthorityConnection(beta, legacy, identity, operator=True)
        await legacy.enroll(None, label='iPad')
        await allow(shared, 'contacts', 'alpha')
        await allow(legacy, 'contacts')
        for authority in (alpha, beta):
            result = await call_iphone(authority, 'contacts.search', {'query': 'Sam'})
            assert result['success'] is True, result
        assert [r['profile'] for r in shared.requests()] == ['alpha']
        assert [r['profile'] for r in legacy.requests()] == ['beta']
        await shared.connection.close()
        await legacy.connection.close()
        assert not any(hosts_of(registry).values())
