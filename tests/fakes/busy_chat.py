"""A chat with a real gateway runner, session authority and agent on a loopback model, whose person
writes while an earlier turn still runs its terminal command.

The model answers by what the newest user message says: ``work NAME`` runs a command that ends when
``NAME.done`` exists and then answers ``NAME finished``; a job report repeats the job's result; anything
else is answered with ``re: TEXT``. ``script`` overrides the answer for a message.
"""

import asyncio
import re
import time
from dataclasses import replace

from agent.stream_delivery import is_writing_text
from agent.subagents import background, registry
from approval import clarify_gateway, gate
from gateway.audience.model import Audience
from gateway.config import GatewayConfig, Platform, PlatformConfig
from gateway.platforms.base import BasePlatformAdapter, SendResult
from gateway.platforms.event import MessageEvent
from gateway.run import GatewayRunner
from gateway.session_authority import initialize_session_authority
from gateway.session_controls import AuthorityConnection
from gateway.session_contract import SessionActor, SessionRef
from gateway.session_local import create_local_session
from gateway.session_local_title import title_new_session
from persistence_assembly import close_stores_under
from terminal_backends.process_registry import process_registry
from tests.fakes.fake_llm_provider import FakeLLMServer, Text, ToolCall, write_hermes_home
from tests.fixtures.storage_holder import raw_holder
from tests.waiting import async_wait_until

_CONFIG = """updates:
  check: false
models_dev:
  url: http://127.0.0.1:9/api.json
skills:
  creation_nudge_interval: 0
memory:
  nudge_interval: 0
tools:
  tool_search:
    enabled: "off"
"""


OWNER = SessionActor("owner", "default", frozenset({"session:read", "session:approve", "session:respond"}), "native")


MESSAGING = [Platform.SLACK, Platform.DISCORD]
CHATS = [Platform.LOCAL, *MESSAGING]


def job_id(note, name):
    return re.search(rf"^- (sa-\w+), started \d\d:\d\d: work {name}$", note, re.MULTILINE)[1]


class ChatStandIn(BasePlatformAdapter):
    def __init__(self, platform):
        super().__init__(PlatformConfig(enabled=True, token="x"), platform)
        self.sent, self.files = [], []

    async def connect(self, *, is_reconnect=False):
        return True

    async def disconnect(self):
        return None

    async def send(self, chat_id, content, reply_to=None, metadata=None):
        self.sent.append((time.monotonic(), chat_id, (metadata or {}).get("thread_id"), content))
        return SendResult(success=True, message_id=f"m{len(self.sent)}")

    async def send_voice(self, chat_id, audio_path, **kwargs):
        self.files.append(audio_path)
        return SendResult(success=True, message_id=f"f{len(self.files)}")

    async def send_clarify(self, chat_id, question, choices, clarify_id, session_key, metadata=None):
        return SendResult(success=True, message_id=f"card-{clarify_id}")

    async def send_typing(self, *args, **kwargs):
        return None

    async def get_chat_info(self, chat_id):
        return {"id": chat_id}


def text_of(message):
    content = message.get("content")
    if isinstance(content, list):
        content = "\n".join(part.get("text", "") for part in content if isinstance(part, dict))
    return content or ""


def first_line(message):
    return (text_of(message).strip().splitlines() or [""])[0]


def busy_chat(monkeypatch, tmp_path, platform, *, extra_config=""):
    chat = (PalChat if platform is Platform.LOCAL else BusyChat)(monkeypatch, tmp_path, platform)
    chat.extra_config = extra_config
    return chat


class BusyChat:
    def __init__(self, monkeypatch, tmp_path, platform):
        self.monkeypatch, self.tmp, self.platform = monkeypatch, tmp_path, platform
        self.home, self.script = tmp_path / ".hermes", {}
        self.model = FakeLLMServer(self._answer)
        self.message_ids, self.owner = 0, OWNER

    def _answer(self, record):
        messages = record["body"]["messages"] if "body" in record else record["messages"]
        at = max(i for i, m in enumerate(messages) if m["role"] == "user")
        asked, since = text_of(messages[at]), messages[at + 1:]
        said = asked.split("[System: Earlier")[0]
        report = "ASYNC DELEGATION COMPLETE"
        for wanted, respond in self.script.items():
            if wanted in said and (report not in said or wanted == report):
                return respond(asked, since)
        if report in said:
            return Text("report: " + said.split("--- RESULT ---")[1].strip().splitlines()[0])
        if (work := re.match(r"(?:\[[^\]]*\] ?)*(?:\w+: )?work (\w+)", asked)) is None:
            return Text("re: " + asked.splitlines()[0])
        if any(m["role"] == "tool" for m in since):
            return Text(f"{work[1]} finished")
        return ToolCall("terminal", {"command": self.command(work[1]), "timeout": 170})

    def command(self, name):
        return f"touch {self.tmp}/{name}.started; until [ -e {self.tmp}/{name}.done ]; do sleep 0.1; done; echo {name}-output"

    async def __aenter__(self):
        import gateway.run as gateway_run
        self.model.start()
        write_hermes_home(self.home, self.model.base_url, extra_config=_CONFIG + self.extra_config)
        self.monkeypatch.setenv("HERMES_HOME", str(self.home))
        for name in ("SLACK_ALLOWED_USERS", "DISCORD_ALLOWED_USERS"):
            self.monkeypatch.setenv(name, "UOWNER,UOTHER")
        self.monkeypatch.setattr(gateway_run, "_hermes_home", self.home)
        self.monkeypatch.setattr(gateway_run, "_resolve_runtime_agent_kwargs", lambda: {
            "api_key": "sk-fake-e2e", "base_url": self.model.base_url, "provider": "custom",
            "api_mode": "chat_completions"})
        await self.start()
        return self

    async def start(self):
        self.runner = GatewayRunner(GatewayConfig(sessions_dir=self.tmp / "sessions"))
        self.adapter = ChatStandIn(self.platform)
        self.adapter.gateway_runner = self.runner
        self.runner.adapters = {} if self.platform is Platform.LOCAL else {self.platform: self.adapter}
        self.authority = await initialize_session_authority(
            self.runner, profile_id="default", instance_id=f"busy-{time.monotonic_ns()}")
        self.runner._wire_adapter_handlers(self.adapter)
        self.runner._running = True
        self.watcher = asyncio.create_task(self.runner._async_delegation_watcher(interval=0.05))

    async def restart(self):
        """A new gateway on the same state after the old process died with its jobs running."""
        await self._stop()
        raw_holder(self.authority.persistence)._execute_write(
            lambda conn: conn.execute("UPDATE async_delegations SET owner_pid=999999999, owner_started_at=1"))
        close_stores_under(self.authority.persistence.scope.profile_dir)
        with background._records_lock:
            background._records.clear()
        await self.start()
        background.restore_undelivered_completions(process_registry.completion_queue)

    async def _stop(self):
        self.runner._running = False
        self.watcher.cancel()
        await asyncio.gather(self.watcher, return_exceptions=True)
        await asyncio.gather(*self.adapter._background_tasks, return_exceptions=True)

    async def __aexit__(self, *_exc):
        for started in self.tmp.glob("*.started"):
            started.with_suffix(".done").touch()
        self.watcher.cancel()

        def settled():
            for card in self.prompts():
                clarify_gateway.cancel(card["prompt_id"])
            for key in list(gate._gateway_queues):
                gate.resolve_gateway_approval(key, "deny", resolve_all=True)
            return not (self.adapter._background_tasks or self.moved() or self.authority.executing
                        or any(live.task and not live.task.done() for live in self.authority.sessions.values()))
        await async_wait_until(settled, timeout=20, interval=0.05, what="the chat's work to end")
        await self._stop()
        close_stores_under(self.authority.persistence.scope.profile_dir)
        self.model.stop()

    async def say(self, text, *, user="UOWNER", is_bot=False, **fields):
        self.message_ids += 1
        source = replace(self.adapter.build_source(chat_id="C1", user_id=user, chat_type="dm"), audience=Audience.OWNER,
                         is_bot=is_bot)
        at = time.monotonic()
        await self.adapter.handle_message(MessageEvent(text=text, source=source, message_id=str(self.message_ids), **fields))
        return at

    async def compress(self):
        await self.say("/compress")

    async def stop(self):
        await self.say("/stop")

    def finish(self, name):
        (self.tmp / f"{name}.done").touch()

    async def working(self, name):
        await async_wait_until(lambda: (self.tmp / f"{name}.started").exists(), timeout=60, what=f"{name} to run its command")

    @property
    def replies(self):
        return [text for _, _, _, text in self.adapter.sent if "home channel" not in text]

    def files(self):
        return self.adapter.files

    async def reply(self, text, timeout=60):
        await async_wait_until(lambda: any(text in sent for sent in self.replies), timeout=timeout,
                               what=f"the reply {text!r}, got {self.replies}")
        return next(at for at, _, _, sent in self.adapter.sent if text in sent)

    def requests(self):
        return [body["messages"] for body in self.model.main_requests()]

    async def idle(self):
        await async_wait_until(lambda: not self.authority.executing.get(self.session_id()), timeout=30,
                               what="an idle chat")

    async def quiet(self):
        """Nothing runs, waits or is still to be reported."""
        await async_wait_until(
            lambda: not (self.moved() or self.authority.executing or self.waiting()
                         or process_registry.completion_queue.qsize() or background.active_count()),
            timeout=30, what="a quiet chat")

    def begun(self):
        """The first message's turn is fixed: a later message is no longer joined to it."""
        return self.authority.executing

    def writing(self):
        return any(state.turn.agent is not None and is_writing_text(state.turn.agent)
                   for state in self.runner._sessions.values())

    def waiting(self):
        return [row for row in self.authority.persistence.admissions.list(session_id=self.session_id())
                if row.status == "queued"]

    @staticmethod
    def moved():
        """The turns that left the chat and still run."""
        return [record for record in list(registry._active_subagents.values()) if record.get("moved_turn")]

    def prompts(self):
        """The cards the Pal app shows for this chat."""
        if not self.authority.sessions:
            return ()
        live = self.authority.sessions[self.session_id()]
        return live.controls.snapshot(self.session_id(), self.authority.executing.get(self.session_id()))

    async def answer(self, card, choice):
        self.authority.sessions[self.session_id()].subscribers["app"] = self.owner
        return await self.authority.respond(
            self.owner, SessionRef("default", self.session_id()), card["execution_generation"], card["prompt_id"],
            {"choice" if card["kind"] == "approval" else "answer": choice}, kind=card["kind"])

    def session_id(self):
        if self.authority.sessions:
            self.last_session_id = next(iter(self.authority.sessions))
        return self.last_session_id

    def rows(self, session_id=None):
        return [row.as_wire_row() for row in self.authority.persistence.messages.read_transcript(
            session_id or self.session_id())]


class PalChat(BusyChat):
    """The bot's own chat in the Pal app: the owner submits over the app's connection and reads its frames."""

    def __init__(self, monkeypatch, tmp_path, platform):
        super().__init__(monkeypatch, tmp_path, platform)
        self.frames, self.chat = [], None

    async def start(self):
        (self.home / "profile.yaml").write_text("ui_meta:\n  hermes-bots:\n    title: Chief\n")
        await super().start()
        connection = AuthorityConnection(self.authority, object(), {"user_id": "UOWNER"})
        self.connection, self.owner = connection, connection.actor
        if self.chat is None:
            self.chat = create_local_session(self.authority, connection.actor, {
                "request_id": "bot", "source": "gui", "cwd": str(self.tmp)})
            title_new_session(self.authority, self.chat, "Bot Chat")
        else:
            await connection.dispatch({"id": 1, "method": "session.resume", "params": {"session_id": self.session_id()}})
        connection.subscriptions[self.session_id()] = "attached"
        self.authority.sessions[self.session_id()].subscribers["app"] = self.owner
        self.frames.clear()
        self.authority.sessions[self.session_id()].event_stream.observers.add(self.frames.append)

    async def say(self, text, *, user="UOWNER"):
        self.message_ids += 1
        at = time.monotonic()
        answer = await self.connection.dispatch({"id": 1, "method": "prompt.submit", "params": {
            "session_id": self.session_id(), "submission_id": f"s{self.message_ids}", "text": text}})
        assert "error" not in answer, answer
        return at

    async def compress(self):
        handle = self.authority._handle(SessionRef("default", self.session_id()))
        answer = await self.connection.dispatch({"id": 1, "method": "session.mutate", "params": {
            "session_id": self.session_id(), "request_id": f"c{time.monotonic_ns()}",
            "expected_revision": handle.revision, "expected_generation": handle.execution_generation,
            "operation": "compress", "payload": {}}})
        return answer

    async def stop(self):
        handle = self.authority._handle(SessionRef("default", self.session_id()))
        answer = await self.connection.dispatch({"id": 1, "method": "session.interrupt", "params": {
            "session_id": self.session_id(), "execution_generation": handle.execution_generation}})
        assert "error" not in answer, answer

    def begun(self):
        return any(state.turn.mover is not None for state in self.runner._sessions.values())

    def session_id(self):
        return self.chat.session_id

    @property
    def replies(self):
        return [f["params"]["payload"]["text"] for f in self.frames
                if f["params"]["type"] == "message.complete" and f["params"]["payload"].get("text")]

    def files(self):
        return [path for text in self.replies for path, _ in BasePlatformAdapter.extract_media(text)[0]]

    async def reply(self, text, timeout=60):
        await async_wait_until(lambda: any(text in sent for sent in self.replies), timeout=timeout,
                               what=f"the reply {text!r}, got {self.replies}")
        return time.monotonic()
