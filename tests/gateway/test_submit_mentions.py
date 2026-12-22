import pytest

from bots import live_delivery, roster_probe
from tests.gateway.test_prompt_queued_controls import _call, _connection
from tests.gateway.test_session_authority_cancel_settlement import _authority
from tools import bot_thread_ledger


def _bot_thread_rows(home):
    with bot_thread_ledger._connect(home) as conn:
        return conn.execute("SELECT * FROM bot_thread_events").fetchall()


@pytest.mark.asyncio
async def test_a_submit_naming_a_bot_is_admitted_here_and_sends_that_bot_nothing(tmp_path, monkeypatch):
    db, authority = _authority(tmp_path, monkeypatch)
    monkeypatch.setattr(authority, '_schedule', lambda ref: None)
    scribe = tmp_path / 'profiles' / 'scribe'
    scribe.mkdir(parents=True)
    (scribe / 'profile.yaml').write_text('ui_meta:\n  hermes-bots:\n    shape: cloud\n', encoding='utf-8')
    deliveries = []
    monkeypatch.setattr(live_delivery, 'find_canonical_live_owner', lambda home: dict(
        profile_home=str(home), session_id='chat', canonical=True, lease_id='lease', live_session_id='chat'))
    monkeypatch.setattr(live_delivery, 'authority_delivery', lambda home, params: deliveries.append(params) or dict(
        status='queued', delivery_id=params['id'], profile_home=str(home), session_id='chat', reply=''))
    roster_probe._reset_cache_for_tests()

    with db:
        reply = await _call(_connection(authority), 'prompt.submit', text='@scribe can you review this?',
                            submission_id='sub-1', mentions=['scribe'])

    admitted = authority.persistence.admissions.list(session_id='s', pending_only=False)
    assert [row.request_id for row in admitted] == ['sub-1']
    assert deliveries == []
    assert _bot_thread_rows(tmp_path) == []
    assert reply['result']['status'] == 'queued' and 'mentions' not in reply['result']
