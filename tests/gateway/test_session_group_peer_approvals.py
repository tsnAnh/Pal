"""A lent bot has no approver on the room: its dangerous terminal command is refused, never run or parked."""
import asyncio
import json
import shlex

import pytest

from tests.gateway.fixtures.local_recovery_probe import daemon, rpc, websocket
from tests.gateway.test_session_group_peer_daemons import (
    Model, _create, _events, _invite, _register, _room_link, _send, _wait_rpc,
    gateways as gateways_fixture,
)

gateways = gateways_fixture
pytestmark = pytest.mark.live_system_guard_bypass


class _ApprovalModel(Model):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        messages = body.get('messages', [])
        last_user = max((i for i, m in enumerate(messages) if m['role'] == 'user'), default=-1)
        finished = not messages or any(m['role'] == 'tool' for m in messages[last_user + 1:])
        message = {'role': 'assistant', 'content': 'PEER_REPLY' if finished else None}
        if not finished:
            message['tool_calls'] = [{'index': 0, 'id': 'approved-tool', 'type': 'function', 'function': {
                'name': 'terminal', 'arguments': json.dumps({'command': self.server.command})}}]
        choice = {'index': 0, 'delta' if body.get('stream') else 'message': message,
                  'finish_reason': 'stop' if finished else 'tool_calls'}
        payload = json.dumps({'id': 'fixture', 'choices': [choice]})
        if body.get('stream'):
            payload = 'data: ' + payload + '\n\ndata: [DONE]\n\n'
        encoded = payload.encode()
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream' if body.get('stream') else 'application/json')
        self.send_header('Content-Length', str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)


@pytest.mark.platforms('posix')
def test_lent_bot_dangerous_command_is_refused_without_a_prompt_and_never_runs(gateways):
    g = gateways(handler=_ApprovalModel)
    config = json.loads((g.target / 'config.yaml').read_text())
    config['platform_toolsets']['api_server'] = ['terminal']
    config['approvals'] = {'mode': 'manual'}
    (g.target / 'config.yaml').write_text(json.dumps(config))
    effects = g.target / 'effects'
    disposable = g.target / 'disposable'
    disposable.mkdir()
    g.target_model.command = (
        f'rm -rf {shlex.quote(str(disposable))}; '
        f'echo ran >> {shlex.quote(str(effects))}')

    async def exercise(home_desc, target_desc):
        async with websocket(g.home, home_desc) as home_ws, websocket(g.target, target_desc) as target_ws:
            catalog = (await _room_link(target_ws))['catalog']
            room = await _create(home_ws, catalog)
            grant = (await _invite(target_ws, room))['grant']
            assert (await _register(home_ws, catalog, grant))['result']['registered']
            for turn in range(1, 3):
                fresh = (await _invite(target_ws, room))['grant']
                assert fresh != grant
                assert (await _register(home_ws, catalog, fresh))['result']['registered']
                grant = fresh
                await _send(home_ws, f'ask-{turn}', '@reviewer run the command')
                replies = await _events(home_ws, 'message.member', count=turn)
                assert [r['payload']['text'] for r in replies] == ['PEER_REPLY'] * turn
                driver = (await rpc(home_ws, 'groups.state', room_id='linked'))['result']['driver_status']
                assert driver['pending_actions'] == []
                assert driver['counts'] == {'settled': turn}
                assert not effects.exists()
                assert disposable.is_dir()

    with daemon(g.root, g.target, g.target_env, barrier=False) as (_, target_desc):
        with daemon(g.root, g.home, g.home_env, barrier=False) as (_, home_desc):
            asyncio.run(exercise(home_desc, target_desc))
