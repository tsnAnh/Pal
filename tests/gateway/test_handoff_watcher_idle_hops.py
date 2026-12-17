import asyncio
import contextlib
import types
from pathlib import Path

import pytest

from gateway import run
from hermes_constants import get_process_hermes_home
from persistence.authority.coordination import PendingHandoff


class _NullScope:
    def __init__(self, _home):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class _Coordination:
    async def list_pending_handoffs(self):
        return []


async def _executor_hops(monkeypatch, profile_count: int) -> int:
    from hermes_cli.goals import manager as goals

    scopes = [(None, None), *((f"p{i}", Path(f"/h/profiles/p{i}")) for i in range(profile_count))]
    monkeypatch.setattr(run, "_handoff_watch_scopes", lambda _runner: scopes)
    monkeypatch.setattr(goals, "_DB_CACHE", {
        str(home): types.SimpleNamespace(coordination=types.SimpleNamespace(has_pending_handoffs=lambda: False))
        for home in (get_process_hermes_home(), *(home for _name, home in scopes[1:]))})

    async def no_sleep(_seconds):
        return None

    monkeypatch.setattr(run.asyncio, "sleep", no_sleep)
    monkeypatch.setattr(run, "_async_profile_runtime_scope", _NullScope)
    hops = []

    async def offload(fn, *args):
        hops.append(fn)
        return await asyncio.to_thread(fn, *args)

    states = iter([True, False])

    class Running:
        def __bool__(self):
            return next(states, False)

    runner = types.SimpleNamespace(
        persistence=types.SimpleNamespace(aio=types.SimpleNamespace(coordination=_Coordination())),
        _running=Running(), _run_in_executor_with_context=offload)
    await asyncio.wait_for(run.GatewayRunner._handoff_watcher(runner, interval=0.0), timeout=10)
    return len(hops)


@pytest.mark.asyncio
async def test_idle_poll_hops_do_not_grow_with_the_profile_count(monkeypatch):
    few = await _executor_hops(monkeypatch, 2)
    many = await _executor_hops(monkeypatch, 12)

    assert many == few


@pytest.mark.asyncio
async def test_a_profile_with_a_pending_handoff_is_still_polled(monkeypatch):
    from hermes_cli.goals import manager as goals

    polled = []

    class Coordination(_Coordination):
        async def list_pending_handoffs(self):
            polled.append(1)
            return [PendingHandoff(session_id="s1", platform="telegram", title="t", started_at=1.0)]

        async def claim_handoff(self, *, session_id):
            return False

    home = Path("/h/profiles/busy")
    monkeypatch.setattr(run, "_handoff_watch_scopes", lambda _runner: [(None, None), ("busy", home)])
    monkeypatch.setattr(goals, "_DB_CACHE", {
        str(home): types.SimpleNamespace(coordination=types.SimpleNamespace(has_pending_handoffs=lambda: True)),
        str(get_process_hermes_home()): types.SimpleNamespace(
            coordination=types.SimpleNamespace(has_pending_handoffs=lambda: False))})

    async def no_sleep(_seconds):
        return None

    monkeypatch.setattr(run.asyncio, "sleep", no_sleep)
    monkeypatch.setattr(run, "_async_profile_runtime_scope", _NullScope)
    states = iter([True, False])

    class Running:
        def __bool__(self):
            return next(states, False)

    runner = types.SimpleNamespace(
        persistence=types.SimpleNamespace(aio=types.SimpleNamespace(coordination=Coordination())),
        _running=Running(), _run_in_executor_with_context=asyncio.to_thread)
    await asyncio.wait_for(run.GatewayRunner._handoff_watcher(runner, interval=0.0), timeout=10)

    assert len(polled) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("launch_store_busy", [False, True])
async def test_the_launch_profile_scope_is_entered_only_while_its_store_holds_a_handoff(monkeypatch, launch_store_busy):
    from hermes_cli.goals import manager as goals
    from tui_gateway import launch_profile_policy

    entered = []
    polled = []

    @contextlib.asynccontextmanager
    async def launch_scope():
        entered.append(1)
        yield

    class Coordination(_Coordination):
        async def list_pending_handoffs(self):
            polled.append(1)
            return []

    monkeypatch.setattr(launch_profile_policy, "async_launch_profile_scope_if_multiplexed", launch_scope)
    monkeypatch.setattr(run, "_handoff_watch_scopes", lambda _runner: [(None, None)])
    monkeypatch.setattr(goals, "_DB_CACHE", {str(get_process_hermes_home()): types.SimpleNamespace(
        coordination=types.SimpleNamespace(has_pending_handoffs=lambda: launch_store_busy))})

    async def no_sleep(_seconds):
        return None

    monkeypatch.setattr(run.asyncio, "sleep", no_sleep)
    states = iter([True, False])

    class Running:
        def __bool__(self):
            return next(states, False)

    runner = types.SimpleNamespace(
        config=types.SimpleNamespace(multiplex_profiles=True),
        persistence=types.SimpleNamespace(aio=types.SimpleNamespace(coordination=Coordination())),
        _running=Running(), _run_in_executor_with_context=asyncio.to_thread)
    await asyncio.wait_for(run.GatewayRunner._handoff_watcher(runner, interval=0.0), timeout=10)

    startup_reclaim_entries = 1
    assert len(entered) - startup_reclaim_entries == len(polled) == (1 if launch_store_busy else 0)
