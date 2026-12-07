"""A scheduled run's own text is for the agent only, so the details it wrote beside a queued clarify
call reach the owner as a normal assistant message in their Bot Chat, before the card.

The owner sees a queued card as one short question line; the run's content in the same turn (the CI
status, the exact text to approve) lived only in the cron session's transcript.
"""
import asyncio
import json
import time
from functools import partial
from types import SimpleNamespace

import pytest
import pytest_asyncio

from agent.agent_runtime_helpers import strip_think_blocks
from agent.inline_tool_executors import INLINE_TOOL_EXECUTORS, InlineToolContext
from gateway import clarify_queue
from gateway.session_authorities import owner_scope
from gateway.session_contract import SessionRef
from gateway.session_cron import bind_owner, unbind_owner
from gateway.session_cron_post import cron_post
from tests.fixtures.storage_read import transcript_rows
from tests.gateway import test_peer_dm_bot_chat_headless as _headless_gateway
from tests.gateway.test_bot_chat_unadoptable_local_title import _deliver
from tests.waiting import async_wait_until
from tools.bot_mode_dm_coordination import ScheduledRun

headless = _headless_gateway.headless
pytestmark = pytest.mark.usefixtures("authority_cwd_in_tmp")

DETAILS = ("CI TitoniumLab is still stuck: mai-tai-dev #14, paint_by_number #23. "
           "Open https://github.com/organizations/TitoniumLab/settings/billing to fix the billing.")
QUESTION = [{"question": "Go ahead with this?", "choices": ["Yes", "No"]}]
CALL = {"id": "call_1", "type": "function",
        "function": {"name": "clarify", "arguments": json.dumps({"questions": QUESTION})}}


@pytest_asyncio.fixture
async def owner(headless, monkeypatch):
    from gateway import session_finite
    from gateway.session_ingress import execute_admission

    stubbed = session_finite.execute_finite_admission

    async def execute(authority, ref, row):
        return await (execute_admission if cron_post(row['payload']) else stubbed)(authority, ref, row)

    authority = headless.authority
    first = await _deliver(authority, 'a')
    await async_wait_until(lambda: headless.executed, timeout=10, interval=.05)
    monkeypatch.setattr(session_finite, 'execute_finite_admission', execute)
    bind_owner(authority)
    yield SimpleNamespace(authority=authority, home=authority.persistence.scope.profile_dir, db=authority.persistence,
                          chat=first['session_id'], monkeypatch=monkeypatch)
    unbind_owner(authority)


def _agent(owner):
    agent = SimpleNamespace(valid_tool_names={'clarify'}, clarify_callback=None, session_id='cron-run-1',
                            _scheduled_run=ScheduledRun('job-ci', 'CI watch'))
    agent._strip_think_blocks = partial(strip_think_blocks, agent)
    return clarify_queue.attach(agent, owner.home, clarify_queue.Origin.CRON)


def _ask(owner, *turns):
    """The run's clarify call as the agent's tool executor makes it: *turns* are the assistant turns
    before the call, the last one carrying it."""
    messages = [{'role': 'user', 'content': 'check the CI'}, *turns]
    ctx = InlineToolContext(effective_task_id='task', tool_call_id='call_1', messages=messages)
    agent = _agent(owner)
    return asyncio.to_thread(lambda: json.loads(INLINE_TOOL_EXECUTORS['clarify'](agent, {'questions': QUESTION}, ctx)))


def _assistant_rows(owner):
    return [row for row in transcript_rows(owner.db, owner.authority.persistence.lineage.tip(owner.chat))
            if row['role'] == 'assistant']


def _cards(owner):
    return clarify_queue.cards(owner.authority, owner.chat, 0)


def _posts(owner):
    rows = owner.authority.persistence.admissions.list(session_id=owner.chat, pending_only=False)
    return [row for row in rows if cron_post(row.payload)]


async def _sweep(owner):
    with owner_scope(owner.authority):
        await clarify_queue.sweep(owner.authority, time.time())


async def _until_card(owner):
    async def tick():
        await _sweep(owner)
        return _cards(owner)
    return await async_wait_until(tick, timeout=15, interval=.05, what='the queued card')


def _turn(content, call=True):
    return {'role': 'assistant', 'content': content, **({'tool_calls': [CALL]} if call else {})}


@pytest.mark.asyncio
async def test_the_details_are_in_the_owners_chat_before_the_card_shows(owner):
    result = await _ask(owner, _turn(DETAILS))
    assert result['outcome'] == 'queued', result
    cards = await _until_card(owner)
    assert len(cards) == 1 and 'Go ahead with this?' in cards[0]['question'], cards
    posted = _assistant_rows(owner)
    assert [row['content'] for row in posted] == [DETAILS], posted
    assert not posted[0].get('display_kind'), 'an ordinary bubble, not a hidden or routine row'


@pytest.mark.asyncio
async def test_the_text_of_an_earlier_turn_is_the_details_when_the_asking_turn_wrote_none(owner):
    await _ask(owner, _turn(DETAILS, call=False), _turn(''))
    await _until_card(owner)
    assert [row['content'] for row in _assistant_rows(owner)] == [DETAILS]


@pytest.mark.asyncio
async def test_what_an_earlier_ask_already_showed_is_not_posted_again(owner):
    earlier = {'role': 'assistant', 'content': 'Earlier summary', 'tool_calls': [{**CALL, 'id': 'call_0'}]}
    await _ask(owner, earlier, _turn(''))
    assert _cards(owner)
    assert _assistant_rows(owner) == [] and _posts(owner) == []


@pytest.mark.asyncio
async def test_secrets_in_the_details_never_reach_the_chat(owner):
    secret = 'ghp_' + 'a1B2c3D4e5F6g7H8i9J0' * 2
    await _ask(owner, _turn(f'The deploy token is {secret}. {DETAILS}'))
    await _until_card(owner)
    text, = [row['content'] for row in _assistant_rows(owner)]
    assert secret not in text and 'billing' in text, text


@pytest.mark.asyncio
async def test_a_run_with_nothing_to_say_posts_nothing_and_shows_its_card(owner):
    await _ask(owner, _turn('  '))
    assert _cards(owner)
    assert _assistant_rows(owner) == [] and _posts(owner) == []


@pytest.mark.asyncio
async def test_nothing_is_posted_when_the_question_was_not_queued(owner):
    owner.monkeypatch.setattr(clarify_queue, 'PENDING_LIMIT', 0)
    result = await _ask(owner, _turn(DETAILS))
    assert result['outcome'] == 'undelivered', result
    await _sweep(owner)
    assert _cards(owner) == () and _assistant_rows(owner) == [] and _posts(owner) == []


@pytest.mark.asyncio
async def test_a_retried_post_lands_once_and_the_card_waits_for_it(owner):
    authority, schedule = owner.authority, owner.authority._schedule
    owner.monkeypatch.setattr(authority, '_schedule', lambda ref: None)
    await _ask(owner, _turn(DETAILS))
    for _ in range(3):
        await _sweep(owner)
    assert len(_posts(owner)) == 1, 'every retry names the one delivery'
    assert _cards(owner) == () and _assistant_rows(owner) == [], 'the card is held while its details are queued'
    schedule(SessionRef(authority.profile_id, owner.chat))
    await _until_card(owner)
    for _ in range(2):
        await _sweep(owner)
    assert [row['content'] for row in _assistant_rows(owner)] == [DETAILS] and len(_posts(owner)) == 1
