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
from gateway import clarify_answer_message, clarify_queue
from gateway.session_authorities import owner_scope
from gateway.session_contract import SessionRef
from gateway.session_cron import bind_owner, unbind_owner
from gateway.session_cron_post import cron_post
from persistence.core.errors import AuthorityRefusal
from tests.fixtures.storage_read import transcript_rows
from tests.gateway import test_peer_dm_bot_chat_headless as _headless_gateway
from tests.gateway.test_bot_chat_unadoptable_local_title import _deliver
from tests.waiting import async_wait_until
from bots.dm_coordination import ScheduledRun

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
                            _scheduled_run=ScheduledRun('job-ci', 'CI watch'),
                            _last_dropped_text=None, _last_dropped_row=None)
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
async def test_text_from_before_the_current_request_is_not_the_details(owner):
    await _ask(owner, _turn('An unrelated earlier reply', call=False),
               {'role': 'user', 'content': 'now something else'}, _turn(''))
    card, = _cards(owner)
    assert card['question'].endswith(': Go ahead with this?') and 'unrelated' not in card['question'], card
    assert _posts(owner) == []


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


SUBJECT = 'CI TitoniumLab is still stuck'


def _later(owner, seconds):
    now = time.time
    owner.monkeypatch.setattr(clarify_queue.time, 'time', lambda: now() + seconds)


def _busy_chat(owner):
    authority, schedule = owner.authority, owner.authority._schedule
    owner.monkeypatch.setattr(authority, '_schedule', lambda ref: None)
    return lambda: schedule(SessionRef(authority.profile_id, owner.chat))


def _capture_notices(owner):
    pushes, reminders = [], []
    owner.monkeypatch.setattr(clarify_queue, 'waiting_on_user',
                              lambda authority, session_id, prompt_id, kind, question='', more=0: pushes.append(question))

    async def offer(home, offered):
        reminders.append(offered.body)

    owner.monkeypatch.setattr(clarify_queue.reach, 'offer', offer)
    return pushes, reminders


def _answer_message(owner, prompt_id):
    owner.monkeypatch.setattr(clarify_queue, 'deliver_resolved', lambda authority: asyncio.sleep(0))
    clarify_queue.answer(owner.authority, owner.chat, prompt_id, {'answer': 'Yes'})
    path = owner.home / 'runtime' / 'clarify_queue' / f'{prompt_id}.json'
    return json.loads(path.read_text(encoding='utf-8'))['message']


def _enqueue(owner, origin, details=DETAILS):
    questions = [{'question': 'Go ahead with this?', 'choices': ['Yes', 'No'], 'multi_select': False}]
    return asyncio.to_thread(clarify_queue.enqueue, owner.home, origin, questions, details)


@pytest.mark.asyncio
async def test_a_busy_chat_holds_the_card_past_any_timer_and_its_clock_starts_when_shown(owner):
    pushes, reminders = _capture_notices(owner)
    release = _busy_chat(owner)
    (owner.home / 'config.yaml').write_text('clarify:\n  timeout: 172800\n', encoding='utf-8')
    await _ask(owner, _turn(DETAILS))
    _later(owner, 10 * 86400)
    for _ in range(3):
        await _sweep(owner)
    assert _cards(owner) == () and pushes == [] and reminders == [] and len(_posts(owner)) == 1
    release()
    card, = await _until_card(owner)
    await _sweep(owner)
    assert card['timeout_s'] > 172000 and reminders == [], card
    assert card['question'].endswith(': Go ahead with this?') and DETAILS not in card['question'], card
    assert len(pushes) == 1 and SUBJECT in pushes[0], pushes
    _later(owner, 25 * 3600)
    await _sweep(owner)
    assert len(reminders) == 1 and SUBJECT in reminders[0], reminders
    message = _answer_message(owner, card['prompt_id'])
    assert SUBJECT in message and 'Go ahead with this?' in message, message


@pytest.mark.asyncio
@pytest.mark.parametrize('receipt', [
    {'status': 'failed', 'refused': True}, {'status': 'failed'}, {'status': 'cancelled'}, {'status': 'ambiguous'},
    'unknown_execution', 'crash'])
async def test_a_post_that_will_not_land_puts_the_details_on_the_card(owner, receipt):
    async def delivery(authority, params):
        if receipt == 'unknown_execution':
            raise AuthorityRefusal(receipt)
        if receipt == 'crash':
            raise RuntimeError('mailbox unreadable')
        return receipt

    pushes, _ = _capture_notices(owner)
    owner.monkeypatch.setattr(clarify_queue, '_bot_delivery', delivery)
    await _ask(owner, _turn(DETAILS))
    card, = await _until_card(owner)
    assert card['question'].index(DETAILS) < card['question'].index('Go ahead with this?'), card
    assert len(pushes) == 1 and SUBJECT in pushes[0], pushes


@pytest.mark.asyncio
@pytest.mark.parametrize('reason', ['runtime_draining', 'runtime_coordination_required', 'storage_unavailable'])
async def test_a_post_refused_for_the_moment_keeps_the_card_held(owner, reason):
    async def delivery(authority, params):
        raise AuthorityRefusal(reason)

    owner.monkeypatch.setattr(clarify_queue, '_bot_delivery', delivery)
    await _ask(owner, _turn(DETAILS))
    _later(owner, 10 * 86400)
    await _sweep(owner)
    assert _cards(owner) == ()


@pytest.mark.asyncio
@pytest.mark.parametrize('origin', [clarify_queue.Origin.WEBHOOK, clarify_queue.Origin.CHILD,
                                    clarify_queue.Origin.BOT, clarify_queue.Origin.OTHER])
async def test_an_origin_with_no_post_carries_redacted_details_on_the_card(owner, origin):
    secret = 'ghp_' + 'a1B2c3D4e5F6g7H8i9J0' * 2
    pushes, _ = _capture_notices(owner)
    await _enqueue(owner, origin, f'{DETAILS}\nThe deploy token is {secret}.')
    card, = await _until_card(owner)
    assert secret not in card['question'], card
    assert card['question'].index('billing') < card['question'].index('Go ahead with this?'), card
    assert _posts(owner) == [] and len(pushes) == 1 and SUBJECT in pushes[0] and secret not in pushes[0], pushes
    message = _answer_message(owner, card['prompt_id'])
    assert SUBJECT in message and secret not in message, message
    assert (clarify_answer_message.UNTRUSTED in message) is (origin is clarify_queue.Origin.WEBHOOK), message


@pytest.mark.asyncio
async def test_a_restart_while_held_keeps_the_card_and_shows_it_once(owner):
    pushes, _ = _capture_notices(owner)
    release = _busy_chat(owner)
    await _ask(owner, _turn(DETAILS))
    await _sweep(owner)
    unbind_owner(owner.authority)
    bind_owner(owner.authority)
    _later(owner, 10 * 86400)
    await _sweep(owner)
    assert _cards(owner) == ()
    release()
    await _until_card(owner)

    async def released():
        with owner_scope(owner.authority):
            await clarify_queue.release_held(owner.authority)

    await asyncio.gather(released(), released(), _sweep(owner))
    assert len(_cards(owner)) == 1 and len(pushes) == 1 and len(_posts(owner)) == 1
