"""A Bot Chat the owner reset (``/new``) still takes every delivery, in the conversation they see now.

The title stays on the conversation's first row; a reset advances only the physical segment its local
receipt names. The producer pinned the compression tip of the titled row, the closed pre-reset segment,
while the door's FIFO entry named the new head, so every delivery was refused ``admission_conflict``
and the sender retried forever.
"""
import pytest

from tests.fixtures.storage_holder import raw_holder
from tests.fixtures.storage_read import session_row
from tests.fixtures.storage_seed import seed_messages, seed_session
from tests.gateway import test_peer_dm_bot_chat_headless as _headless_gateway
from tests.gateway.test_bot_chat_unadoptable_local_title import _deliver, _session_ids
from tests.waiting import async_wait_until

headless = _headless_gateway.headless

_LEGACY = '20261102_234858_06dbba'


def _admission_targets(db):
    rows = raw_holder(db)._read_all("SELECT request_id, target_session_id FROM session_admissions WHERE request_id LIKE 'bot:%' ORDER BY seq")
    return [target for _request, target in rows]


def _settled(db):
    return all(status == 'terminal' for (status,) in raw_holder(db)._read_all("SELECT status FROM session_admissions"))


@pytest.mark.parametrize('adopted_legacy', [True, False], ids=['adopted-legacy-desktop', 'local'])
@pytest.mark.parametrize('viewer_closed', [False, True], ids=['open', 'ws-orphan-reap'])
@pytest.mark.asyncio
async def test_a_reset_bot_chat_takes_deliveries_in_its_current_head(headless, monkeypatch, adopted_legacy, viewer_closed):
    import gateway.session_worker_reservation as reservation
    from persistence.conversation.sessions import TitleSource
    monkeypatch.setattr(reservation, 'owner_worker_subject', lambda: 'uid:1000')  # the fixture's native subject
    db = headless.authority.persistence
    if adopted_legacy:
        seed_session(db, _LEGACY, 'desktop', title='Bot Chat', hidden=True)
        seed_messages(db, _LEGACY, {'role': 'user', 'content': 'earlier'})
    owner = (await _deliver(headless.authority, 'a'))['session_id']
    await async_wait_until(lambda: len(headless.executed) == 1, timeout=10, interval=.05)
    await async_wait_until(lambda: _settled(db), timeout=10, interval=.05)
    assert (owner == _LEGACY) is adopted_legacy and session_row(db, owner)['chat_id'] == owner

    head = headless.authority.runner.session_store.reset_session(headless.authority.sessions[owner].route).session_id
    if viewer_closed:
        db.sessions.end(head, 'ws_orphan_reap')
    db.sessions.set_auto_title(head, 'Host update tunnel restart failure', source=TitleSource.LLM)
    assert head != owner and db.sessions.get_by_title('Bot Chat').session_id == owner

    for key in 'bc':
        assert (await _deliver(headless.authority, key))['session_id'] == owner
    await async_wait_until(lambda: len(headless.executed) == 3, timeout=10, interval=.05)
    assert _admission_targets(db) == [owner] * 3, 'one FIFO, keyed by the conversation that holds the title'
    assert db.bindings.receipt(owner).current_target == head
    assert session_row(db, head)['end_reason'] is None
    assert db.sessions.get_by_title('Bot Chat').session_id == owner and len(_session_ids(db)) == 2


@pytest.mark.asyncio
async def test_a_reset_bot_chat_is_still_the_bot_chat_to_its_agent(headless, monkeypatch):
    from types import SimpleNamespace
    import gateway.session_worker_reservation as reservation
    from agent.system_prompt import is_bot_chat
    from agent.tool_yield_budget import resolve_yield_policy
    from persistence.conversation.sessions import TitleSource
    from bots import roster_probe as bot_mode_probe
    from tools.message_agent_tool import message_agent_authorized
    monkeypatch.setattr(reservation, 'owner_worker_subject', lambda: 'uid:1000')
    monkeypatch.setattr(bot_mode_probe, 'is_bot_mode_managed', lambda home: True)
    db = headless.authority.persistence
    owner = (await _deliver(headless.authority, 'a'))['session_id']
    await async_wait_until(lambda: len(headless.executed) == 1, timeout=10, interval=.05)
    await async_wait_until(lambda: _settled(db), timeout=10, interval=.05)
    head = headless.authority.runner.session_store.reset_session(headless.authority.sessions[owner].route).session_id
    db.sessions.set_auto_title(head, 'Host update tunnel restart failure', source=TitleSource.LLM)
    seed_session(db, 'other', 'desktop', title='Weekend plans')

    def agent(session_id):
        return SimpleNamespace(persistence=db, session_id=session_id, _session_db=object(), _session_title_hint=None)

    for session_id, expected in ((owner, True), (head, True), ('other', False)):
        assert is_bot_chat(agent(session_id)) is expected
        assert message_agent_authorized(agent(session_id)) is expected
        assert (resolve_yield_policy(agent(session_id), {}) is not None) is expected
