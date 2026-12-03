"""An idle Bot Chat is compacted in the background by a real gateway, once, and only when it is worth it."""
import asyncio
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sqlite3
import threading
import uuid

import pytest

from gateway.session_idle_compaction import IdlePolicy
from tests.gateway.fixtures.local_recovery_probe import child_env, daemon, rpc, websocket
from tests.waiting import async_wait_until

IDLE_AFTER = 15
USAGE = {"prompt_tokens": 2000, "completion_tokens": 10, "total_tokens": 2010,
         "prompt_tokens_details": {"cached_tokens": 1000}}


class CachingModel(BaseHTTPRequestHandler):
    """A provider that reports prompt-cache reads, and answers the summarizer with a known summary."""

    def log_message(self, *args):
        pass

    def do_GET(self):
        self.reply("application/json", b'{"data": []}')

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.requests.append(body)
        summary = "You are a summarization agent" in json.dumps(body)
        message = {"role": "assistant", "content": "SUMMARY_RETAINED_FACTS" if summary else "ORDINARY_REPLY"}
        base = {"id": "fixture", "created": 1, "model": "fixture"}
        if not body.get("stream"):
            self.reply("application/json", json.dumps({**base, "usage": USAGE, "choices": [
                {"index": 0, "message": message, "finish_reason": "stop"}]}).encode())
            return
        frames = [{**base, "choices": [{"index": 0, "delta": message, "finish_reason": "stop"}]},
                  {**base, "choices": [], "usage": USAGE}]
        self.reply("text/event-stream", ("".join(f"data: {json.dumps(frame)}\n\n" for frame in frames)
                                         + "data: [DONE]\n\n").encode())

    def reply(self, kind, payload):
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


@pytest.mark.parametrize("compression", [{"idle_compact_after_seconds": 0}, {"enabled": False,
                                         "idle_compact_after_seconds": 3600}])
def test_turned_off(compression):
    assert IdlePolicy.from_config(compression) is None


def test_due_only_in_the_hour_after_the_limit():
    policy = IdlePolicy(after_seconds=3600, worth_tokens=100)
    assert [policy.due(idle) for idle in (3599, 3600, 7199, 7200)] == [False, True, True, False]


def test_a_summarized_chat_must_have_grown_again():
    policy = IdlePolicy(after_seconds=3600, worth_tokens=1000)
    grown = [{"role": "user", "content": "word " * 1200}]
    summary = {"role": "user", "content": "facts", "_compressed_summary": True}
    assert policy.worth(grown)
    assert not policy.worth([summary, *grown])
    assert policy.worth([summary, *grown, *grown])


@pytest.mark.parametrize("reset_first", [False, True])
def test_an_idle_bot_chat_is_compacted_without_a_message(tmp_path, reset_first):
    root = Path(__file__).resolve().parents[2]
    home, user = tmp_path / "state", tmp_path / "user"
    home.mkdir(mode=0o700)
    user.mkdir()
    peer = ThreadingHTTPServer(("127.0.0.1", 0), CachingModel)
    peer.requests = []
    thread = threading.Thread(target=peer.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{peer.server_port}/v1"
    (home / "config.yaml").write_text(json.dumps({
        "gateway": {"multiplex_profiles": False},
        "model": {"provider": "custom", "default": "original", "base_url": url},
        "auxiliary": {"title_generation": {"enabled": False},
                      "compression": {"provider": "custom", "model": "summary", "base_url": url}},
        "memory": {"memory_enabled": False, "user_profile_enabled": False},
        "platform_toolsets": {"cli": []},
        "compression": {"protect_first_n": 1, "protect_last_n": 2, "idle_compact_after_seconds": IDLE_AFTER}}))
    (home / "models_dev_cache.json").write_text(json.dumps({"custom": {"id": "custom", "models": {
        name: {"id": name, "name": name, "limit": {"context": 1000000, "output": 4000}}
        for name in ("original", "summary")}}}))
    (home / "profile.yaml").write_text(json.dumps({"ui_meta": {"hermes-bots": {"title": "Chief"}}}))
    env = child_env()
    env.update(HOME=str(user), USERPROFILE=str(user), HERMES_HOME=str(home), PYTHONPATH=str(root),
               OPENAI_API_KEY="loopback-only", OPENAI_BASE_URL=url, PYTHONUNBUFFERED="1")

    def query(sql):
        with closing(sqlite3.connect(f"file:{home / 'state.db'}?mode=ro", uri=True)) as db:
            return db.execute(sql).fetchall()

    def archived():
        return query("SELECT count(*) FROM messages WHERE active=0 AND compacted=1")[0][0]

    def settled(count):
        rows = query("SELECT status FROM session_admissions")
        return len(rows) == count and all(status == "terminal" for status, in rows)

    def summaries():
        return sum("You are a summarization agent" in json.dumps(body) for body in peer.requests)

    async def run(desc):
        async with websocket(home, desc) as ws:
            async def call(method, **params):
                reply = await rpc(ws, method, **params)
                assert "result" in reply, reply
                return reply["result"]

            async def turn(text, count):
                await call("prompt.submit", session_id=chat, input_id=text[:10], text=text)
                await async_wait_until(lambda: settled(count), timeout=30, what=text[:10])
            await call("bot_relay.deliver", id=uuid.uuid4().hex, profile="default", message="[Message from @sender] HI",
                       author={"id": "bot:peer/sender", "name": "Sender", "is_bot": True})
            await async_wait_until(lambda: settled(1), timeout=30, what="first turn")
            chat = query("SELECT id FROM sessions WHERE title='Bot Chat'")[0][0]
            opened = await call("session.resume", session_id=chat)
            if reset_first:
                await call("session.mutate", session_id=chat, request_id="reset", operation="reset", payload={},
                           expected_revision=opened["revision"], expected_generation=opened["execution_generation"])
            for index in range(8):
                await turn(f"HISTORY_{index} " + "older words " * 4000, index + 2)
            assert archived() == 0
            await async_wait_until(lambda: archived() > 0, timeout=90, what="background compaction")
            assert settled(9) and summaries() == 1
            await turn("AFTER_IDLE", 10)
            assert "SUMMARY_RETAINED_FACTS" in json.dumps(peer.requests[-1]["messages"])
            assert summaries() == 1

    try:
        with daemon(root, home, env, barrier=False) as (_, desc):
            try:
                asyncio.run(run(desc))
            except BaseException:
                print((home / "restart.log").read_text()[-6000:])
                raise
    finally:
        peer.shutdown()
        peer.server_close()
        thread.join(timeout=5)
