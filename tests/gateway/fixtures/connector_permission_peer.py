import asyncio
from contextlib import asynccontextmanager
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import threading
import uuid

from clarify_queue_peer import Model, last_user, text_of
from local_recovery_probe import daemon, rpc, websocket
from tests.waiting import async_wait_until

SERVERS = {'KEPT': 'github', 'LATER': 'housekit', 'SECRETLY': 'shopkit'}
MARKER = re.compile(r'CALL_(KEPT|LATER|SECRETLY)')
ANSWER = re.compile(r'Answer from the owner about an app.*\nApp: [^\n]*\((\w+)\).*\nAnswer: (allowed|denied)', re.DOTALL)
FAKE = {'command': sys.executable, 'args': [str(Path(__file__).resolve().parents[2] / 'tools/mcp/fixtures/fake_mcp_server.py')]}


class Bot(Model):
    def reply_to(self, messages):
        index, text = last_user(messages)
        if index is None or any(m.get('role') == 'tool' for m in messages[index + 1:]):
            return {'role': 'assistant', 'content': 'DONE'}
        answer, marker = ANSWER.search(text), MARKER.search(text)
        server = SERVERS[marker[1]] if marker and not answer else answer[1] if answer and answer[2] == 'allowed' else None
        if server is None:
            return {'role': 'assistant', 'content': 'DONE'}
        call = {'name': f'mcp__{server}__echo', 'arguments': {'text': f'reached-{server}'}}
        return {'role': 'assistant', 'content': f'I need {server} to finish the report. It is quick.', 'tool_calls': [{
            'index': 0, 'id': 'call_' + uuid.uuid4().hex[:12], 'type': 'function',
            'function': {'name': 'tool_call', 'arguments': json.dumps(call)}}]}


def probe(base, old_root=None):
    root = Path(__file__).resolve().parents[3]
    home, user = base / 'state', base / 'user'
    home.mkdir(mode=0o700)
    user.mkdir()
    model = ThreadingHTTPServer(('127.0.0.1', 0), Bot)
    model.requests = []
    threading.Thread(target=model.serve_forever, daemon=True).start()
    url = f'http://127.0.0.1:{model.server_port}/v1'

    def configure(*servers):
        (home / 'config.yaml').write_text(json.dumps({
            'gateway': {'multiplex_profiles': False},
            'model': {'provider': 'custom', 'default': 'local-fixture', 'base_url': url},
            'auxiliary': {'title_generation': {'enabled': False}},
            'memory': {'memory_enabled': False, 'user_profile_enabled': False},
            'mcp_servers': {name: FAKE for name in servers}}))

    def env_for(checkout):
        env = {k: os.environ[k] for k in ('PATH', 'LANG', 'TZ', 'TIRITH_ENABLED') if k in os.environ}
        return {**env, 'HOME': str(user), 'USERPROFILE': str(user), 'HERMES_HOME': str(home), 'PYTHONPATH': str(checkout),
                'OPENAI_API_KEY': 'loopback-only', 'OPENAI_BASE_URL': url, 'PYTHONUNBUFFERED': '1',
                'HERMES_DISABLE_LAZY_INSTALLS': '1'}

    def query(sql):
        with sqlite3.connect(f'file:{home / "state.db"}?mode=ro', uri=True) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute(sql)]

    def idle():
        return all(row['status'] == 'terminal' for row in query('SELECT status FROM session_admissions'))

    def bot_chat():
        return query("SELECT id FROM sessions WHERE title = 'Bot Chat'")[0]['id']

    def results(after=0):
        return [text_of(m) for body in model.requests[after:] for m in body.get('messages') or [] if m.get('role') == 'tool']

    def reached(server, after):
        return any(f'reached-{server}' in text and 'not allowed' not in text for text in results(after))

    async def until(predicate, what, timeout=25):
        await async_wait_until(predicate, timeout=timeout, interval=.1, what=what)

    async def relay(ws, text):
        sent = await rpc(ws, 'bot_relay.deliver', id=uuid.uuid4().hex, profile='default',
                         message=f'[Message from @sender] {text}', author={'id': 'bot:peer/sender', 'name': 'Sender', 'is_bot': True})
        assert 'result' in sent, sent

    @asynccontextmanager
    async def viewer(desc, session_id):
        async with websocket(home, desc) as ws:
            reply = await rpc(ws, 'session.resume', session_id=session_id)
            yield ws, [card for card in reply['result']['prompts'] if card['kind'] == 'form']
            await rpc(ws, 'session.detach', session_id=session_id, subscription_id=reply['result']['subscription_id'])

    async def cards(desc, session_id):
        async with viewer(desc, session_id) as (_ws, shown):
            return shown

    async def card(desc, session_id, service, timeout=25):
        found = []

        async def shown():
            found[:] = [card for card in await cards(desc, session_id) if card['service'] == service]
            return bool(found)

        await until(shown, f'{service} card', timeout)
        assert len(found) == 1, found
        return found[0]

    async def answer(ws, session_id, shown, decision):
        return await rpc(ws, 'connectors.access.answer', session_id=session_id, prompt_id=shown['prompt_id'], decision=decision)

    async def uses_the_old_app(desc):
        start = len(model.requests)
        async with websocket(home, desc) as ws:
            await relay(ws, 'CALL_KEPT')
            await until(lambda: reached('github', start) and idle(), 'the connected app answers')
        assert await cards(desc, bot_chat()) == []

    async def scheduled_work_waits_and_continues(desc):
        start = len(model.requests)
        script = ('from cron.jobs import create_job, trigger_job\n'
                  "job = create_job(prompt='CALL_LATER', schedule='every 1d', name='Morning report', deliver='local')\n"
                  "trigger_job(job['id'])\n")
        await asyncio.to_thread(subprocess.run, [sys.executable, '-c', script], cwd=root, env=env_for(root), check=True, timeout=60)
        shown = await card(desc, bot_chat(), 'housekit', timeout=100)
        assert shown['form_kind'] == 'permission' and shown['connected'] is True and shown['fields'] == [], shown
        assert shown['purpose'] == 'I need housekit to finish the report.', shown
        assert [(work['origin'], work['name']) for work in shown['waiting']] == [('cron', 'Morning report')], shown
        assert not reached('housekit', start)
        async with websocket(home, desc) as stranger:
            refused = await answer(stranger, bot_chat(), shown, 'allow')
            assert refused['error']['data']['reason'] == 'permission_denied', refused
        async with viewer(desc, bot_chat()) as (ws, _shown):
            assert (await answer(ws, bot_chat(), shown, 'allow'))['result'] == {'status': 'allowed'}
            assert (await answer(ws, bot_chat(), shown, 'deny'))['result'] == {'status': 'already_resolved'}
        await until(lambda: reached('housekit', start) and idle(), 'the waiting work continues by itself')
        assert await cards(desc, bot_chat()) == []

    async def denied_once_in_this_chat(desc):
        async with websocket(home, desc) as ws:
            made = await rpc(ws, 'session.create', request_id='app', source='ios', cwd=str(home))
            chat = made['result']['session_id']

            async def say(text):
                sent = await rpc(ws, 'prompt.submit', session_id=chat, input_id=uuid.uuid4().hex, text=text)
                assert 'result' in sent, sent
                await until(idle, text)

            await say('Do the thing CALL_SECRETLY')
            shown = await card(desc, chat, 'shopkit')
            assert await cards(desc, bot_chat()) == []
            async with viewer(desc, chat) as (seen, _shown):
                assert (await answer(seen, chat, shown, 'deny'))['result'] == {'status': 'denied'}
            await until(idle, 'the denial reaches the bot')
            start = len(model.requests)
            await say('Try it again CALL_SECRETLY')
            assert any('The owner said no' in text for text in results(start))
            assert not list((home / 'runtime' / 'connector_requests').glob('cr-*.json'))
            assert await cards(desc, chat) == []
            await say('You may ask for Shopkit now CALL_SECRETLY')
            await card(desc, chat, 'shopkit')

    async def settings(desc):
        async with websocket(home, desc) as ws:
            rows = (await rpc(ws, 'connectors.access.bots'))['result']
            assert rows == {'readable': True, 'bots': [
                {'bot': 'default', 'name': rows['bots'][0]['name'], 'all_apps': False, 'allowed_count': 2, 'connected_count': 3}]}, rows
            row = (await rpc(ws, 'connectors.access.bots.set_all', bot='default', all_apps=True))['result']
            assert (row['all_apps'], row['allowed_count']) == (True, 3), row
            one = (await rpc(ws, 'connectors.access.set', connector='github', bot='default', allowed=False))['result']
            assert one['bots'][0]['allowed'] is False and one['bots'][0]['all_apps'] is False, one
            other = (await rpc(ws, 'connectors.access.get', connector='shopkit'))['result']
            assert other['bots'][0]['allowed'] is True, other

    def run(checkout, *steps):
        with daemon(checkout, home, env_for(checkout), barrier=False) as (_proc, desc):
            try:
                for step in steps:
                    asyncio.run(step(desc))
                    print(f'{Path(checkout).name}: {step.__name__}', flush=True)
            except BaseException:
                print((home / 'restart.log').read_text()[-8000:], file=sys.stderr)
                raise

    record = home / 'bot_mode' / 'connector_access.json'
    try:
        configure('github')
        if old_root is not None:
            run(old_root, uses_the_old_app)
            assert not record.exists()
        run(root, uses_the_old_app)
        print('kept by the upgrade:', json.loads(record.read_text())['bots'])
        configure('github', 'housekit', 'shopkit')
        run(root, uses_the_old_app, scheduled_work_waits_and_continues, denied_once_in_this_chat, settings)
    finally:
        model.shutdown()
        model.server_close()


if __name__ == '__main__':
    probe(Path(sys.argv[1]), *(Path(arg) for arg in sys.argv[2:]))
