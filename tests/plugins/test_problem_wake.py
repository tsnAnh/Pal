import json
import logging
import socket

import pytest
import pytest_asyncio
from aiohttp import web
from aiohttp.test_utils import TestServer

from gateway.config import PlatformConfig
from gateway.platforms.webhook import WebhookAdapter
from tests.gateway.bots_harness import bots_state, install_state
from tests.gateway.devices_harness import write_profile_config
from tests.gateway.fixtures.webhook_route_authority import mount_authority
from tests.gateway.test_problem_reports import CHAT_LINE, PROBLEM, TOKEN, owner, sent, status

install = pytest.fixture(install_state)
bots = pytest_asyncio.fixture(bots_state)

PROMPT = 'Problem report {report}. Run: hermes diag problem show {report}'
SECRET = 'made-up-route-secret-for-tests'


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


@pytest.fixture
def port(bots):
    number = free_port()
    write_profile_config(bots.root, 'model:\n  default: launch-model\nplugins:\n  enabled: [problem-wake]\n'
                         f'platforms:\n  webhook:\n    enabled: true\n    extra: {{host: 127.0.0.1, port: {number}}}\n')
    return number


def subscribe(bots, secret=SECRET):
    (bots.root / 'webhook_subscriptions.json').write_text(json.dumps({'problem-report': {
        'secret': secret, 'signature': 'generic', 'prompt': PROMPT, 'events': [], 'deliver': 'log',
        'profile': 'default'}}))


@pytest_asyncio.fixture
async def listener(bots, port):
    woken: list[str] = []
    adapter = WebhookAdapter(PlatformConfig(enabled=True, extra={'host': '127.0.0.1', 'port': port}))

    async def turn(event):
        woken.append(event.text)

    adapter.handle_message = turn
    app = web.Application()
    mount_authority(app, adapter)
    app.router.add_post('/webhooks/{route_name}', adapter._handle_webhook)
    server = TestServer(app, host='127.0.0.1', port=port)

    async def start():
        await server.start_server()

    yield type('Listener', (), {'woken': woken, 'start': staticmethod(start)})
    await server.close()


@pytest.mark.asyncio
async def test_a_new_problem_wakes_once_with_only_the_report_number_and_a_repeat_wakes_nobody(
        bots, listener, caplog):
    caplog.set_level(logging.DEBUG)
    subscribe(bots)
    await listener.start()
    connection = owner(bots)
    box = {'version': 1, 'body': f'made-up box token={TOKEN}', 'chat': f'{CHAT_LINE} {TOKEN}'}
    first = await sent(connection, number=1, problem=PROBLEM, black_box=box, sentence=f'broke {TOKEN}')
    await sent(connection, number=1, problem=PROBLEM)
    await sent(connection, number=2, problem=PROBLEM, black_box=box, include_chat=True)
    await status(connection, first)
    assert listener.woken == [PROMPT.replace('{report}', str(first))]
    for planted in (TOKEN, CHAT_LINE):
        assert planted not in json.dumps(listener.woken) and planted not in caplog.text


@pytest.mark.asyncio
async def test_a_wake_that_fails_is_offered_again_and_lands_once(bots, listener, caplog):
    connection = owner(bots)
    first = await sent(connection, problem=PROBLEM)
    subscribe(bots)
    await status(connection, first)
    await listener.start()
    assert listener.woken == []
    subscribe(bots, secret='made-up-secret-the-sender-does-not-hold')
    await status(connection, first)
    assert listener.woken == [PROMPT.replace('{report}', str(first))]
    await status(connection, first)
    assert len(listener.woken) == 1
    assert SECRET not in caplog.text


@pytest.mark.asyncio
@pytest.mark.parametrize('where', ['environment', 'dotenv'])
async def test_the_wake_reaches_a_listener_whose_port_is_set_only_by_webhook_port(bots, listener, port, monkeypatch, where):
    write_profile_config(bots.root, 'model:\n  default: launch-model\nplugins:\n  enabled: [problem-wake]\n'
                         'platforms:\n  webhook:\n    enabled: true\n    extra: {host: 127.0.0.1}\n')
    if where == 'environment':
        monkeypatch.setenv('WEBHOOK_PORT', str(port))
    else:
        monkeypatch.delenv('WEBHOOK_PORT', raising=False)
        (bots.root / '.env').write_text(f'WEBHOOK_PORT={port}\n')
    connection = owner(bots)
    first = await sent(connection, problem=PROBLEM)
    subscribe(bots)
    await listener.start()
    await status(connection, first)
    assert listener.woken == [PROMPT.replace('{report}', str(first))]
    await status(connection, first)
    assert len(listener.woken) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize('spelling', ['top-level', 'gateway-section'])
async def test_the_wake_reaches_a_listener_whose_port_uses_another_supported_spelling(bots, listener, port, spelling):
    section = {
        'top-level': f'platforms:\n  webhook:\n    enabled: true\n    host: 127.0.0.1\n    port: {port}\n',
        'gateway-section': f'gateway:\n  platforms:\n    webhook:\n      enabled: true\n      extra: {{host: 127.0.0.1, port: {port}}}\n',
    }[spelling]
    write_profile_config(bots.root, 'model:\n  default: launch-model\nplugins:\n  enabled: [problem-wake]\n' + section)
    connection = owner(bots)
    first = await sent(connection, problem=PROBLEM)
    subscribe(bots)
    await listener.start()
    await status(connection, first)
    assert listener.woken == [PROMPT.replace('{report}', str(first))]
