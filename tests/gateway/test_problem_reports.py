import asyncio
import base64
import json
import logging
import sqlite3
import threading
import time
from contextlib import closing
from types import SimpleNamespace

import pytest
import pytest_asyncio

from agent.file_safety import get_read_block_error
from gateway import diag_ledger, problem_reports
from tests.gateway.bots_harness import FULL, bots_state, install_state
from tests.gateway.devices_harness import call
from tests.hermes_cli.test_plugins import _make_plugin_dir
from tui_gateway.ws import _parse_error_preview

install = pytest.fixture(install_state)
bots = pytest_asyncio.fixture(bots_state)

TOKEN = 'ghp_' + 'Zz9fake0' * 5
CHAT_LINE = 'made-up chat line about a purple teapot'
PNG = b'\x89PNG\r\n\x1a\n'
PROBLEM = {'source': 'gateway', 'method': 'chat.install.status', 'reason': 'internal', 'code': 5001}
KIB = 1024


CONSUMER = """import pathlib, time
    here = pathlib.Path(__file__).parent
    def receive(report, **_):
        deadline = time.monotonic() + 5
        while (here / 'hold').exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        reject = here / 'reject'
        if reject.exists() and int(reject.read_text()) == report:
            return False
        refuse = here / 'refuse'
        if refuse.exists():
            if answer := refuse.read_text():
                return {'false': False, 'zero': 0, 'empty': ''}[answer]
            raise RuntimeError('consumer down')
        with (here / 'seen').open('a') as handle:
            handle.write(f'{report}\\n')
        return True
    ctx.register_hook('on_problem_report', receive)"""


@pytest.fixture
def consumer(bots):
    folder = _make_plugin_dir(bots.root / 'plugins', 'report-listener', register_body=CONSUMER, home=bots.root)
    seen = folder / 'seen'
    return SimpleNamespace(
        refuse=folder / 'refuse', reject=folder / 'reject', hold=folder / 'hold',
        seen=lambda: [int(line) for line in seen.read_text().split()] if seen.exists() else [])


def report(number=1, **over):
    return {'key': f'report-key-{number:08d}', 'sentence': 'it stopped', 'device': 'Test Phone',
            'app_version': '1.0 (7)', 'black_box': {'version': 1, 'body': 'made-up box'}, **over}


def owner(bots):
    return bots.connect('default', host=True, capabilities=FULL)


def join_announcer():
    for thread in threading.enumerate():
        if thread.name == 'problem-announce':
            thread.join(10)


async def settled(connection, method, params):
    response = await call(connection, method, params)
    await asyncio.to_thread(join_announcer)
    return response


async def send(connection, **params):
    return await settled(connection, 'diag.problem.send', report(**params))


async def sent(connection, **params):
    response = await send(connection, **params)
    assert 'result' in response, response
    return response['result']['report']


async def status(connection, number):
    return await settled(connection, 'diag.problem.status', {'report': number})


def rows(bots, query='SELECT * FROM reports ORDER BY number'):
    path = bots.root / 'problem_reports' / 'problem_reports.db'
    if not path.exists():
        return []
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.row_factory = sqlite3.Row
        return [dict(row) for row in conn.execute(query)]


@pytest.mark.asyncio
async def test_a_resend_is_one_report_and_one_event(bots, consumer):
    connection = owner(bots)
    shot = base64.b64encode(PNG + b'pixels').decode()
    first = await sent(connection, problem=PROBLEM, screenshot=shot)
    assert await sent(connection, problem=PROBLEM, screenshot=shot) == first
    assert [r['number'] for r in rows(bots)] == [first] and rows(bots)[0]['screenshot'] == PNG + b'pixels'
    assert consumer.seen() == [first]
    path = bots.root / 'problem_reports'
    assert path.stat().st_mode & 0o777 == 0o700
    assert (path / 'problem_reports.db').stat().st_mode & 0o777 == 0o600


@pytest.mark.asyncio
async def test_an_interrupted_send_leaves_nothing_and_the_resend_lands(bots, consumer, monkeypatch):
    connection = owner(bots)

    def disk_dies(*_args):
        raise sqlite3.OperationalError(CHAT_LINE)

    with monkeypatch.context() as patch:
        patch.setattr(problem_reports, '_prune', disk_dies)
        response = await send(connection, problem=PROBLEM)
    assert response['error']['code'] == 5001 and CHAT_LINE not in json.dumps(response), response
    assert rows(bots) == [] and rows(bots, 'SELECT * FROM groups') == []
    assert consumer.seen() == []
    number = await sent(connection, problem=PROBLEM)
    assert consumer.seen() == [number]


@pytest.mark.asyncio
async def test_repeats_join_one_group_and_the_sentence_never_groups(bots, consumer):
    connection = owner(bots)
    first = await sent(connection, number=1, problem=PROBLEM)
    repeat = await sent(connection, number=2, problem=PROBLEM, sentence='other words')
    alone = await sent(connection, number=3)
    also_alone = await sent(connection, number=4)
    other = await sent(connection, number=5, problem={**PROBLEM, 'code': None})
    joined = [(await status(connection, n))['result']['joined'] for n in (first, repeat, alone, also_alone, other)]
    assert joined == [0, 1, 0, 0, 0]
    assert consumer.seen() == [first, alone, also_alone, other]


@pytest.mark.asyncio
async def test_a_new_problem_waits_until_a_consumer_takes_it_and_is_then_never_repeated(bots, consumer):
    connection = owner(bots)
    consumer.refuse.touch()
    first = await sent(connection, number=1, problem=PROBLEM)
    second = await sent(connection, number=2)
    assert consumer.seen() == []
    consumer.refuse.unlink()
    assert (await status(connection, first))['result']['state'] == 'received'
    assert consumer.seen() == [first, second]
    await sent(connection, number=1, problem=PROBLEM)
    await sent(connection, number=3, problem=PROBLEM)
    assert consumer.seen() == [first, second]


@pytest.mark.asyncio
@pytest.mark.parametrize('answer', ['false', 'zero', 'empty'])
async def test_a_falsy_return_does_not_take_a_problem(bots, consumer, answer):
    connection = owner(bots)
    consumer.refuse.write_text(answer)
    first = await sent(connection, problem=PROBLEM)
    consumer.refuse.unlink()
    await status(connection, first)
    await status(connection, first)
    assert consumer.seen() == [first]


@pytest.mark.asyncio
async def test_a_problem_that_is_always_refused_does_not_hold_back_newer_ones(bots, consumer):
    connection = owner(bots)
    consumer.reject.write_text('1')
    first = await sent(connection, number=1, problem=PROBLEM)
    second = await sent(connection, number=2)
    assert first == 1 and consumer.seen() == [second]
    consumer.reject.unlink()
    await status(connection, first)
    assert consumer.seen() == [second, first]


@pytest.mark.asyncio
async def test_send_and_status_reply_while_the_consumer_is_still_busy(bots, consumer):
    connection = owner(bots)
    consumer.hold.touch()
    first = (await call(connection, 'diag.problem.send', report(1, problem=PROBLEM)))['result']['report']
    second = (await call(connection, 'diag.problem.send', report(2)))['result']['report']
    assert (await call(connection, 'diag.problem.status', {'report': first}))['result']['state'] == 'received'
    assert consumer.seen() == []
    consumer.hold.unlink()
    await asyncio.to_thread(join_announcer)
    assert consumer.seen() == [first, second]


@pytest.mark.asyncio
async def test_a_delivery_cut_off_by_a_crash_is_retried_after_its_claim_expires(bots, consumer):
    connection = owner(bots)
    consumer.refuse.touch()
    first = await sent(connection)
    rows(bots, f'UPDATE groups SET claimed_at = {time.time()}')
    consumer.refuse.unlink()
    await status(connection, first)
    assert consumer.seen() == []
    rows(bots, f'UPDATE groups SET claimed_at = {time.time() - problem_reports.CLAIM_SECONDS - 5}')
    await status(connection, first)
    assert consumer.seen() == [first]


@pytest.mark.asyncio
async def test_an_expired_report_is_never_announced_and_its_group_goes_with_it(bots, consumer):
    connection = owner(bots)
    consumer.refuse.touch()
    stale = await sent(connection, number=1, problem=PROBLEM)
    later = await sent(connection, number=2, problem=PROBLEM)
    await sent(connection, number=3)
    rows(bots, f'UPDATE reports SET received_at = 0 WHERE number != {later}')
    consumer.refuse.unlink()
    await status(connection, stale)
    assert consumer.seen() == [later]
    assert len(rows(bots, 'SELECT * FROM groups')) == 1


def test_the_agent_file_tools_cannot_read_reports(bots):
    for name in ('', '/problem_reports.db', '/problem_reports.db-wal'):
        assert get_read_block_error(f'{bots.root}/problem_reports{name}')

@pytest.mark.asyncio
async def test_status_is_readable_as_later_units_set_it(bots):
    connection = owner(bots)
    number = await sent(connection)
    before = (await status(connection, number))['result']
    assert before == {'report': number, 'state': 'received', 'joined': 0, 'workaround': None,
                      'received_at': before['received_at']}
    assert problem_reports.set_status(number, problem_reports.State.FIXING, f'restart, then use {TOKEN}')
    after = (await status(connection, number))['result']
    assert after['state'] == 'fixing' and after['workaround'].startswith('restart') and TOKEN not in after['workaround']
    assert problem_reports.set_status(number, problem_reports.State.NEW_BUILD)
    assert (await status(connection, number))['result']['workaround'] == after['workaround']
    missing = await status(connection, number + 1)
    assert missing['error']['code'] == 4404 and missing['error']['data']['reason'] == 'not_found'


@pytest.mark.asyncio
async def test_only_the_owner_sends_or_reads(bots):
    for method, params in (('diag.problem.send', report()), ('diag.problem.status', {'report': 1})):
        refused = await call(bots.connect('alpha'), method, params)
        assert refused['error']['data']['reason'] == 'owner_only', refused
    assert rows(bots) == []


@pytest.mark.asyncio
async def test_over_size_and_unknown_shapes_are_refused_and_nothing_is_stored(bots, caplog):
    caplog.set_level(logging.DEBUG)
    connection = owner(bots)
    box = {'version': 1, 'body': 'b'}
    refused = [
        {'black_box': {**box, 'body': 'a' * (KIB * KIB + 1)}},
        {'black_box': {**box, 'body': '\u00e9' * (KIB * KIB // 2 + 1)}},
        {'black_box': {**box, 'chat': 'c' * (256 * KIB + 1)}, 'include_chat': True},
        {'black_box': {**box, 'version': 2}},
        {'sentence': 's' * 2001},
        {'sentence': '\ud800'},
        {'screenshot': base64.b64encode(PNG.ljust(4 * KIB * KIB + 1, b'x')).decode()},
        {'screenshot': base64.b64encode(b'GIF89a').decode()},
        {'screenshot': 'not base64 ' + CHAT_LINE},
        {'key': 'short'},
        {'problem': {**PROBLEM, 'method': CHAT_LINE}},
        {'unexpected': CHAT_LINE},
    ]
    for over in refused:
        response = await call(connection, 'diag.problem.send', {**report(), **over})
        assert response['error']['data']['reason'] == 'invalid_params', (list(over), response['error'])
        assert CHAT_LINE not in json.dumps(response)
    assert rows(bots) == [] and CHAT_LINE not in caplog.text


@pytest.mark.asyncio
async def test_secrets_and_unsent_chat_reach_neither_the_store_nor_logs(bots, caplog):
    caplog.set_level(logging.DEBUG)
    connection = owner(bots)
    box = {'version': 1, 'body': f'event token={TOKEN} done', 'chat': f'{CHAT_LINE} {TOKEN}'}
    first = await send(connection, sentence=f'broke with {TOKEN}', device=f'phone {TOKEN}', black_box=box)
    replies = [first, await status(connection, first['result']['report'])]
    stored = b''.join(p.read_bytes() for p in (bots.root / 'problem_reports').rglob('*') if p.is_file())
    assert b'broke with' in stored and b'event token=' in stored
    for secret in (TOKEN, CHAT_LINE):
        assert secret.encode() not in stored
        assert secret not in json.dumps(replies) and secret not in caplog.text
        assert secret not in json.dumps(diag_ledger.recent(minutes=10, limit=200))
    assert rows(bots)[0]['chat'] is None
    await sent(connection, number=2, black_box=box, include_chat=True)
    kept = rows(bots)[1]['chat']
    assert CHAT_LINE in kept and TOKEN not in kept


@pytest.mark.asyncio
async def test_a_redactor_failure_stores_nothing(bots, monkeypatch):
    monkeypatch.setattr('agent.redact.redact_sensitive_text', lambda *a, **k: 1 / 0)
    response = await send(owner(bots))
    assert response['error']['code'] == 5001, response
    assert rows(bots) == []


@pytest.mark.asyncio
async def test_age_count_and_total_size_limits_prune_the_oldest(bots, monkeypatch):
    connection = owner(bots)
    stale = await sent(connection, number=1, problem=PROBLEM)
    rows(bots, f'UPDATE reports SET received_at = {time.time() - problem_reports.RETENTION_SECONDS - 5}')
    assert (await status(connection, stale))['error']['data']['reason'] == 'not_found'
    monkeypatch.setattr(problem_reports, 'MAX_REPORTS', 2)
    kept = [await sent(connection, number=n, problem=PROBLEM) for n in (2, 3, 4)]
    assert [r['number'] for r in rows(bots)] == kept[1:]
    assert rows(bots)[-1]['joined'] == 2
    monkeypatch.setattr(problem_reports, 'MAX_TOTAL_BYTES', 500)
    big = await sent(connection, number=5, black_box={'version': 1, 'body': 'b' * 2000})
    assert [r['number'] for r in rows(bots)] == [big]


@pytest.mark.parametrize('head', [
    '{"method": "diag.problem.send", "params": {"sentence": "',
    r'{"method": "diag\u002eproblem.send", "params": {"sentence": "',
    '{"params": {"sentence": "',
    r'{"params": {"sent\u0065nce": "',
    '{"params": {"black_box": {"version": 1, "body": "',
    '{"params": {"screenshot": "',
])
def test_a_malformed_problem_report_frame_is_never_previewed(head):
    assert CHAT_LINE not in _parse_error_preview(head + CHAT_LINE)
