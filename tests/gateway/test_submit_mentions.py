"""``prompt.submit`` with ``mentions`` on the canonical authority: the admitted message also goes to each
tagged bot through the bot-to-bot path, and nothing else about the submit changes."""
import pytest

from tests.fixtures.bot_mentions import add_bot_profiles, install_fakes
from tests.gateway.test_prompt_queued_controls import _call, _connection
from tests.gateway.test_session_authority_cancel_settlement import _authority
from bots import roster_probe as bot_mode_probe
from tools.message_agent_tool import FAN_OUT_MAX

TYPED = "@Scribe can you review this?"


@pytest.fixture
def mentions_owner(tmp_path, monkeypatch):
    db, authority = _authority(tmp_path, monkeypatch)
    monkeypatch.setattr(authority, '_schedule', lambda ref: None)
    add_bot_profiles(tmp_path, ('scribe', 'coder'))
    env, release = install_fakes(monkeypatch, tmp_path)
    yield db, authority, env
    release.set()
    bot_mode_probe._reset_cache_for_tests()


def _admissions(authority):
    return [row.request_id for row in authority.persistence.admissions.list(session_id='s', pending_only=False)]


@pytest.mark.asyncio
async def test_an_admitted_submit_hands_its_text_to_each_tagged_bot_and_reports_it(mentions_owner):
    db, authority, env = mentions_owner
    with db:
        reply = await _call(_connection(authority), 'prompt.submit', text=TYPED, submission_id='sub-1',
                            mentions=['scribe', 'ghost', 'default', 'scribe'])
    result = reply['result']
    assert result['status'] == 'queued'
    assert result['mentions'] == [{'bot': 'scribe', 'status': 'delivered'}, {'bot': 'ghost', 'status': 'failed'}]
    (params,) = env.delivered_to('scribe')
    assert TYPED in params['message'] and params['author']['id'] == 'bot:default'
    assert _admissions(authority) == ['sub-1']


@pytest.mark.asyncio
async def test_a_retry_with_the_same_submission_id_delivers_to_a_tagged_bot_once(mentions_owner):
    db, authority, env = mentions_owner
    with db:
        first = await _call(_connection(authority), 'prompt.submit', text=TYPED, submission_id='sub-1', mentions=['scribe'])
        retry = await _call(_connection(authority), 'prompt.submit', text=TYPED, submission_id='sub-1', mentions=['scribe'])
    assert first['result']['mentions'] == retry['result']['mentions'] == [{'bot': 'scribe', 'status': 'delivered'}]
    assert len(env.authority.records) == 1
    assert _admissions(authority) == ['sub-1']


@pytest.mark.asyncio
async def test_a_delivery_failure_leaves_the_submit_admitted(mentions_owner):
    db, authority, env = mentions_owner
    env.authority.failure = RuntimeError('authority crashed')
    with db:
        reply = await _call(_connection(authority), 'prompt.submit', text=TYPED, submission_id='sub-1', mentions=['scribe'])
    assert reply['result']['status'] == 'queued'
    assert reply['result']['mentions'] == [{'bot': 'scribe', 'status': 'failed'}]
    assert _admissions(authority) == ['sub-1']


@pytest.mark.asyncio
async def test_a_refused_submit_delivers_nothing(mentions_owner):
    db, authority, env = mentions_owner
    authority.runner._draining = True
    with db:
        reply = await _call(_connection(authority), 'prompt.submit', text=TYPED, submission_id='sub-1', mentions=['scribe'])
    assert reply['error']['data']['reason'] == 'runtime_draining'
    assert env.authority.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize('raw', ['scribe', [3], ['bad id'], [f'bot{i}' for i in range(FAN_OUT_MAX + 1)]])
async def test_malformed_mentions_are_invalid_params_and_admit_nothing(mentions_owner, raw):
    db, authority, env = mentions_owner
    with db:
        reply = await _call(_connection(authority), 'prompt.submit', text=TYPED, submission_id='sub-1', mentions=raw)
    assert reply['error']['data']['reason'] == 'invalid_params'
    assert _admissions(authority) == [] and env.authority.calls == []


@pytest.mark.asyncio
async def test_a_submit_without_mentions_is_unchanged(mentions_owner):
    db, authority, env = mentions_owner
    with db:
        reply = await _call(_connection(authority), 'prompt.submit', text=TYPED, submission_id='sub-1')
    assert reply['result']['status'] == 'queued' and 'mentions' not in reply['result']
    assert env.authority.calls == []
