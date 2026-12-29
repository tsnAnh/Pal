"""Journey: restart while a session waits on a clarification.

One ordinary daemon (real authority, SQLite, in-process agent loop with the real clarify tool,
loopback model). The session has a turn parked on its prompt and durable followers queued behind it
when the owner goes away. After a fresh daemon starts:
- after a graceful stop the stale prompt is gone from the snapshot and answering its old id is refused,
  before and after the FIFO moves on; after a crash the question is restored and its answer queues;
- a crash leaves the parked turn ``unknown`` and holds its followers until /discard (no replay);
  a graceful stop settles it ``interrupted`` and the followers resume on their own;
- every input reaches the model exactly once; a session's waiting followers (one sender, one
  setting) reach it together as ONE ordered follow-up message per recovery pop, each still settled
  on its own receipt row; a lost turn never rides along.
"""
import asyncio
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import signal
import sqlite3
import threading
import time

import pytest

from tests.gateway.fixtures.local_recovery_probe import child_env, daemon, rpc, websocket
from tests.waiting import async_wait_until

FOLLOWERS = ('CLARIFY_FOLLOWER_1', 'CLARIFY_FOLLOWER_2')
ASK = 'ASK_CLARIFY'
# The recovery drain pops a session's waiting followers into one turn, in FIFO order.
BATCH = '\n'.join(FOLLOWERS)


class PromptModel(BaseHTTPRequestHandler):
    """The ASK turn calls the clarify tool; every other user turn is answered directly."""

    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        messages = body.get('messages', [])
        last = messages[-1] if messages else {}
        text = next((m.get('content', '') for m in reversed(messages) if m['role'] == 'user'), '')
        if messages:
            self.server.requests.append({'text': str(text), 'after_tool': last.get('role') == 'tool',
                                         'users': [m.get('content') for m in messages if m['role'] == 'user']})
        message = {'role': 'assistant', 'content': 'ACK_' + str(text)}
        if last.get('role') == 'user' and text == ASK:
            args = {'questions': [{'question': 'Pick a color', 'choices': ['BLUE', 'GREEN']}]}
            message = {'role': 'assistant', 'content': None, 'tool_calls': [{
                'index': 0, 'id': 'call_clarify', 'type': 'function',
                'function': {'name': 'clarify', 'arguments': json.dumps(args)}}]}
        finish = 'tool_calls' if 'tool_calls' in message else 'stop'
        frame = {'id': 'local', 'model': 'prompt-model', 'choices': [{'index': 0, 'delta': message, 'finish_reason': finish}],
                 'usage': {'prompt_tokens': 1, 'completion_tokens': 1, 'total_tokens': 2}}
        if body.get('stream'):
            payload, kind = ('data: ' + json.dumps(frame) + '\n\ndata: [DONE]\n\n').encode(), 'text/event-stream'
        else:
            frame['choices'][0]['message'] = frame['choices'][0].pop('delta')
            payload, kind = json.dumps(frame).encode(), 'application/json'
        try:
            self.send_response(200)
            self.send_header('Content-Type', kind)
            self.send_header('Content-Length', str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            pass


@pytest.mark.platforms('linux')
@pytest.mark.parametrize('restart', ['crash', 'graceful'])
def test_restart_fences_open_prompts_and_never_reruns_work(tmp_path, restart):
    root = Path(__file__).resolve().parents[2]
    home, user = tmp_path / 'state', tmp_path / 'user'
    home.mkdir(mode=0o700)
    user.mkdir()
    peer = ThreadingHTTPServer(('127.0.0.1', 0), PromptModel)
    peer.requests = []
    thread = threading.Thread(target=peer.serve_forever, daemon=True)
    thread.start()
    url = f'http://127.0.0.1:{peer.server_port}/v1'
    (home / 'config.yaml').write_text(json.dumps({
        'gateway': {'multiplex_profiles': False},
        'model': {'provider': 'custom', 'default': 'prompt-model', 'base_url': url},
        'auxiliary': {'title_generation': {'enabled': False}}, 'terminal': {'cwd': str(home)},
        'agent': {'clarify_timeout': 120}, 'platform_toolsets': {'cli': ['clarify']}}))
    env = child_env() | {k: os.environ[k] for k in ('TIRITH_ENABLED',) if k in os.environ}
    env.update(HOME=str(user), USERPROFILE=str(user), HERMES_HOME=str(home), PYTHONPATH=str(root),
               OPENAI_API_KEY='loopback-only', OPENAI_BASE_URL=url, PYTHONUNBUFFERED='1')

    def admissions():
        with closing(sqlite3.connect(f'file:{home / "state.db"}?mode=ro', uri=True)) as db:
            db.row_factory = sqlite3.Row
            return {r['request_id']: dict(r) for r in db.execute(
                'SELECT admission_id,request_id,target_session_id,status,outcome,generation,seq FROM session_admissions')}

    def reached(text):
        return sum(r['text'] == text and not r['after_tool'] for r in peer.requests)

    def mentioned(name):
        return sum(name in r['text'] for r in peer.requests)

    async def call(ws, method, **params):
        reply = await rpc(ws, method, **params)
        assert 'result' in reply, reply
        return reply['result']

    async def until(predicate, timeout=40):
        await async_wait_until(predicate, timeout=timeout, interval=.03, what='admission rows')

    async def answer(ws, sid, prompt):
        reply = await rpc(ws, 'clarify.respond', session_id=sid, prompt_id=prompt['prompt_id'],
                          execution_generation=prompt['execution_generation'], answer='BLUE')
        return reply.get('error', {}).get('data', {}).get('reason') or reply.get('error', {}).get('message') or reply['result']

    before = {}

    async def first(desc, owner):
        async with websocket(home, desc) as ws:
            sid = (await call(ws, 'session.create', source='cli', request_id='journey-clarify', cwd=str(home),
                              model='prompt-model', provider='custom', base_url=url,
                              toolsets=['clarify']))['session_id']
            before['session'] = sid
            await call(ws, 'prompt.submit', session_id=sid, input_id=ASK, text=ASK)
            prompt = None
            deadline = time.monotonic() + 30
            while prompt is None:
                snapshot = await call(ws, 'session.resume', session_id=sid)
                prompt = next((p for p in snapshot['prompts'] if p['kind'] == 'clarify'), None)
                if prompt is None:
                    assert time.monotonic() < deadline, ('no open clarify prompt', snapshot)
                    await asyncio.sleep(.03)
            before['prompt'] = prompt
            for name in FOLLOWERS:
                receipt = await call(ws, 'prompt.submit', session_id=sid, input_id=name, text=name)
                before.setdefault('receipts', {})[name] = receipt['admission_id']
            rows = admissions()
            assert {k: rows[k]['status'] for k in rows} == {ASK: 'started', **{name: 'queued' for name in FOLLOWERS}}, rows
            if restart == 'graceful':
                owner.send_signal(signal.SIGTERM)
            else:
                owner.kill()
            await asyncio.to_thread(owner.wait, 60)
        before['stopped'] = {k: (r['status'], r['outcome']) for k, r in admissions().items()}

    async def second(desc):
        async with websocket(home, desc) as ws:
            sid = before['session']
            prompt_id = before['prompt']['prompt_id']
            snapshot = await call(ws, 'session.resume', session_id=sid)
            if restart == 'crash':
                assert len(snapshot['prompts']) == 1, snapshot['prompts']
                restored = snapshot['prompts'][0]
                assert restored['prompt_id'] == prompt_id
                assert restored['restored'] is True
                assert restored['choices'] == before['prompt']['choices']
                assert await answer(ws, sid, before['prompt']) == {'status': 'resolved', 'prompt_id': prompt_id}
            else:
                assert snapshot['prompts'] == [], snapshot['prompts']
                assert await answer(ws, sid, before['prompt']) == 'stale_generation'
            if restart == 'crash':
                lost = [r for r in snapshot['pending'] if r['status'] == 'unknown']
                assert [r['input_id'] for r in lost] == [ASK], snapshot['pending']
                queued = [r['input_id'] for r in snapshot['pending'] if r['status'] == 'queued']
                assert queued == list(FOLLOWERS), snapshot['pending']
                # Unknown work holds the FIFO: nothing ran behind it before the operator decides.
                assert not any(mentioned(name) for name in FOLLOWERS)
                lost = next(r for r in (await call(ws, 'session.resume', session_id=sid))['pending']
                            if r['status'] == 'unknown')
                await call(ws, 'prompt.resolve_unknown', session_id=sid, admission_id=lost['admission_id'],
                           execution_generation=lost['execution_generation'])
            await until(lambda: all(r['status'] == 'terminal' for r in admissions().values()))
            late = await answer(ws, sid, before['prompt'])
            assert late == ('stale_generation' if restart == 'graceful'
                            else {'status': 'already_resolved', 'prompt_id': prompt_id}), late
            # Receipt identity survives the restart and the grouped settlement: a retry of each
            # follower returns its original admission, never a new turn.
            for name in FOLLOWERS:
                retried = await call(ws, 'prompt.submit', session_id=sid, input_id=name, text=name)
                assert retried['admission_id'] == before['receipts'][name], (name, retried)
            return await call(ws, 'session.resume', session_id=sid)

    try:
        with daemon(root, home, env, barrier=False) as (owner, desc):
            asyncio.run(first(desc, owner))
        if restart == 'graceful':
            # A planned stop cancels the parked turns (a decision, not uncertainty); no follower ran.
            assert before['stopped'][ASK] == ('terminal', 'interrupted'), before['stopped']
        else:
            assert before['stopped'][ASK] == ('started', None), before['stopped']
        assert not any(mentioned(name) for name in FOLLOWERS)
        with daemon(root, home, env, barrier=False) as (_, desc):
            final = asyncio.run(second(desc))
        settled = admissions()
        # Exactly once: a lost/cancelled turn never rides the followers' user turn (an unclosed
        # tail would be merged into it and re-sent as part of that request).
        assert reached(ASK) == 1, [r['text'] for r in peer.requests]
        # One recovery pop: both followers reach the model once, together, in FIFO order, and
        # never also as turns of their own.
        expected_batch = f"{BATCH}\n(Reply to your question: Pick a color)\nBLUE" if restart == 'crash' else BATCH
        carrying = [r for r in peer.requests if any(name in r['text'] for name in FOLLOWERS)]
        assert [r['text'] for r in carrying] == [expected_batch], [r['text'] for r in peer.requests]
        assert carrying[0]['users'] == [ASK, expected_batch], carrying[0]['users']
        assert not carrying[0]['after_tool']
        assert not any(r['after_tool'] and r['text'] == ASK for r in peer.requests), 'clarify tool resumed'
        history = json.dumps(final['messages'])
        assert json.dumps('ACK_' + expected_batch)[1:-1] in history, history[-2000:]
        assert final['prompts'] == []
        # Each follower keeps its own row and settles on it; together they were one execution,
        # never the lost turn's.
        assert [settled[n]['admission_id'] for n in FOLLOWERS] == [before['receipts'][n] for n in FOLLOWERS]
        assert [settled[n]['outcome'] for n in FOLLOWERS] == ['completed'] * len(FOLLOWERS), settled
        assert len({settled[n]['generation'] for n in FOLLOWERS}) == 1, settled
        assert settled[FOLLOWERS[0]]['generation'] != settled[ASK]['generation'], settled
        print(json.dumps({'restart': restart, 'stopped': before['stopped'], 'settled': settled,
                          'requests': [r['text'] for r in peer.requests]}))
    finally:
        peer.shutdown()
        peer.server_close()
        thread.join(timeout=5)
