"""Recovering native rows after a hot-serve must not hold the gateway's event loop.

``hermes bot create`` asks the multiplexer to serve the new profile, and the reconcile then recovers
queued native rows in every serving ledger. That pass resolved the owner of every routing entry with one
store read each, per ledger, on the loop: a host with tens of thousands of routes and a few dozen bots
froze the gateway for ~30 s, so the new bot's first control-socket call (and every other client's)
waited for it. A ledger with nothing queued needs no lookups, and one that does reads them off the loop.
Real GatewayRunner, SessionAuthority and SQLite; the transport is stubbed.
"""
import threading

import pytest

from tests.fixtures.storage_seed import seed_messages

ROUTES = 25


async def _gateway(tmp_path, monkeypatch):
    from gateway.config import GatewayConfig, Platform, PlatformConfig
    from gateway.run import GatewayRunner
    from gateway.session_ingress_context import register_transport_home
    from tests.gateway.test_command_bypass_active_session import _StubAdapter

    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    monkeypatch.setenv('TELEGRAM_ALLOWED_USERS', '42')
    monkeypatch.setattr('gateway.run._hermes_home', tmp_path)
    monkeypatch.setattr('hermes_state.DEFAULT_DB_PATH', tmp_path / 'state.db')
    runner = GatewayRunner(GatewayConfig(multiplex_profiles=False, sessions_dir=tmp_path / 'sessions'))
    adapter = _StubAdapter(PlatformConfig(enabled=True, token='fixture', typing_indicator=False), Platform.TELEGRAM)
    adapter.gateway_runner = runner
    runner.adapters = {Platform.TELEGRAM: adapter}
    runner._wire_adapter_handlers(adapter)
    register_transport_home(runner, None, tmp_path)
    return runner, adapter


def _owner_lookups(monkeypatch, authority):
    lookups = []
    resolve = authority.logical_owner

    def logical_owner(session_id):
        lookups.append(threading.get_ident())
        return resolve(session_id)
    monkeypatch.setattr(authority, 'logical_owner', logical_owner)
    return lookups


async def _routed_chats(runner, adapter, authority):
    for index in range(ROUTES):
        source = adapter.build_source(chat_id=f'c{index}', chat_type='dm', user_id='42')
        entry = runner.session_store.get_or_create_session(source)
        seed_messages(authority.persistence, authority.logical_owner(entry.session_id),
                      {'role': 'user', 'content': 'hello'})


@pytest.mark.asyncio
async def test_a_ledger_with_nothing_queued_costs_no_per_route_lookups(tmp_path, monkeypatch):
    from gateway.run_runtime import recover_profile_native_sessions
    from gateway.session_authority import initialize_session_authority
    runner, adapter = await _gateway(tmp_path, monkeypatch)
    try:
        authority = await initialize_session_authority(runner, profile_id=str(tmp_path), instance_id='hot-serve')
        await _routed_chats(runner, adapter, authority)
        lookups = _owner_lookups(monkeypatch, authority)
        assert await recover_profile_native_sessions(runner, authority) == {}
        assert lookups == []
    finally:
        runner.session_store.close_all_db_handles()


@pytest.mark.asyncio
async def test_queued_rows_are_still_bound_and_their_lookups_leave_the_loop(tmp_path, monkeypatch):
    from gateway.platforms.event import MessageEvent
    from gateway.run_runtime import recover_profile_native_sessions
    from gateway.session_authority import initialize_session_authority
    from gateway.session_ingress_context import native_callback
    from hermes_constants import get_hermes_home
    runner, adapter = await _gateway(tmp_path, monkeypatch)
    try:
        first = await initialize_session_authority(runner, profile_id=str(tmp_path), instance_id='before-crash')
        first._schedule = lambda ref: None
        await _routed_chats(runner, adapter, first)
        source = adapter.build_source(chat_id='queued', chat_type='dm', user_id='42')
        event = MessageEvent(text='lost human input', source=source, message_id='head')
        with native_callback(runner, event, get_hermes_home()):
            receipt = await first.admit_native(event)
        second = await initialize_session_authority(runner, profile_id=str(tmp_path), instance_id='after-restart')
        second._schedule = lambda ref: None
        lookups = _owner_lookups(monkeypatch, second)
        assert await recover_profile_native_sessions(runner, second) == {receipt.ref.session_id: 'ready'}
        assert len(lookups) >= ROUTES and threading.get_ident() not in lookups
    finally:
        runner.session_store.close_all_db_handles()
