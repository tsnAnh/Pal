"""Ingress admissions commit off the owner loop: a SQLite writer held by another process must
not freeze every session, timer and socket while a producer waits for its ACK (andrexibiza-21,
JoaoMarcos44-R7). One row per ingress admission site this lane owns (see SWEEP_owner-loop-writes)."""
import asyncio
import sqlite3
import threading
import time

import pytest
from persistence_assembly import close_stores_under, store_location


async def _webhook(tmp_path):
    from gateway.config import Platform, PlatformConfig
    from gateway.platforms.webhook import WebhookAdapter
    from gateway.run import GatewayRunner
    from gateway.session_authority import SessionAuthority, initialize_session_authority
    runner = GatewayRunner()
    authority = await initialize_session_authority(runner, profile_id='default', instance_id='off-loop')
    authority._schedule = lambda ref: None  # the admission write is the subject, not the turn
    adapter = WebhookAdapter(PlatformConfig(enabled=True, extra={'host': '127.0.0.1', 'routes': {'off-loop': {'secret': 'owned'}}}))
    adapter.gateway_runner = runner
    runner.adapters[Platform.WEBHOOK] = adapter
    runner._wire_adapter_handlers(adapter)
    assert isinstance(authority, SessionAuthority)
    return authority, lambda: adapter._admit_agent_run(
        {}, 'hi', 'n1', time.time(), route_config={}, route_name='off-loop', profile=None, event_type='probe')


@pytest.mark.asyncio
@pytest.mark.parametrize('site', [_webhook], ids=['webhook._admit_agent_run'])
async def test_ingress_admission_never_blocks_the_owner_loop_on_a_held_writer(tmp_path, monkeypatch, site):
    monkeypatch.setenv('HERMES_HOME', str(tmp_path))
    authority, admit = await site(tmp_path)
    held, release = threading.Event(), threading.Event()

    def hold_writer():
        conn = sqlite3.connect(store_location(authority.persistence.scope), timeout=30)
        conn.execute('BEGIN IMMEDIATE')
        held.set()
        release.wait(30)
        conn.rollback()
        conn.close()
    holder = threading.Thread(target=hold_writer, daemon=True)
    holder.start()
    assert await asyncio.to_thread(held.wait, 10)
    try:
        task = asyncio.create_task(admit())
        # A loop parked in a blocking BEGIN IMMEDIATE runs no ticks until the writer lets go (held
        # 30 s here; the store's write patience is 20 s), so no gap between ticks reaches 2 s.
        ticks, last = 0, time.monotonic()
        while ticks < 10:
            await asyncio.sleep(0.05)
            ticks += 1
            gap, last = time.monotonic() - last, time.monotonic()
            assert gap < 2.0, f'owner loop stalled behind the held writer ({gap:.1f}s before tick {ticks})'
        assert not task.done(), 'the admission must wait for the writer, not skip the commit'
    finally:
        release.set()
    assert await asyncio.wait_for(task, 30) == 'accepted'
    rows = [row for sid in authority.sessions for row in authority.persistence.admissions.list(session_id=sid)]
    assert [row.status for row in rows] == ['queued']  # committed before the ACK, as before
    await asyncio.to_thread(holder.join, 10)
    await asyncio.to_thread(close_stores_under, authority.persistence.scope.profile_dir)
