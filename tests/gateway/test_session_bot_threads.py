import json
import sqlite3
import textwrap
from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio

from bots import roster_probe as bot_mode_probe
from persistence.conversation.lineage import CompressionChild
from persistence.conversation.messages import NewMessage
from persistence_assembly import open_persistence, profile_scope, store_location
from tests.fixtures.storage_read import transcript_rows
from tests.fixtures.storage_seed import seed_messages
from tools.bot_dm_wire import BOT_REPLY_RULE_SUFFIX

def _profile(root: Path, name: str, display_name: str) -> Path:
    home = root / "profiles" / name
    home.mkdir(parents=True)
    (home / "profile.yaml").write_text(textwrap.dedent(f"""\
        display_name: {display_name}
        ui_meta:
          hermes-bots:
            shape: cloud
        """), encoding="utf-8")
    return home


class _Agent:
    def __init__(self, home: Path, session_id: str):
        self._session_db = SimpleNamespace(db_path=str(home / "state.db"))
        self.persistence = SimpleNamespace(scope=SimpleNamespace(profile_dir=home),
                                           sessions=SimpleNamespace(get_title=lambda _sid: "Bot Chat"))
        self.session_id = session_id
        self._session_title_hint = None
        self._bot_mode_protocol = True


async def _bot(home: Path, replies: dict, monkeypatch):
    from gateway.config import GatewayConfig
    from gateway.session import SessionStore
    from gateway.session_authority import initialize_session_authority
    from gateway.session_contract import SessionActor
    from gateway.session_controls import AuthorityConnection
    from gateway.session_local import create_local_session
    from gateway.session_local_title import title_new_session

    store = SessionStore(home / "sessions", GatewayConfig())
    persistence = open_persistence(profile_scope(home=home))
    store._db = persistence
    runner = SimpleNamespace(session_store=store, _session_db=persistence, adapters={}, _draining=False,
                             _evict_cached_agent=lambda route: None)
    runner._adapter_for_source = lambda source: runner.adapters.get(source.platform)
    authority = await initialize_session_authority(runner, profile_id=str(home), instance_id=f"i-{home.name}",
                                                   persistence=persistence)
    reader = AuthorityConnection(authority, object(), {"user_id": "uid:1000"})
    owner = SessionActor(reader.actor.subject, str(home), frozenset({"session:create", "session:read", "session:submit"}),
                      "native")
    chat = create_local_session(authority, owner, {"request_id": "bot", "source": "gui", "cwd": str(home),
                                                    "model": "fixture", "toolsets": []})
    title_new_session(authority, chat, "Bot Chat")
    replies[str(home.resolve())] = []
    return SimpleNamespace(home=home, authority=authority, db=persistence, chat=chat.session_id, reader=reader,
                           sender=SimpleNamespace(authority=authority, actor=owner), replies=replies[str(home.resolve())])


@pytest_asyncio.fixture
async def pair(tmp_path, monkeypatch):
    root = tmp_path / ".hermes"
    root.mkdir()
    alpha_home, beta_home = _profile(root, "alpha", "Alpha"), _profile(root, "beta", "Beta")
    monkeypatch.setenv("HERMES_HOME", str(root))
    from gateway import run
    monkeypatch.setattr(run, "_load_gateway_config", lambda: {"platform_toolsets": {"cli": []}})
    bot_mode_probe._reset_cache_for_tests()
    replies: dict = {}

    async def execute(authority, ref, row):
        store = authority.persistence
        seed_messages(store, ref.session_id, {"role": "user", "content": row["payload"]["text"],
                                              "platform_message_id": row["request_id"],
                                              "display_kind": "internal_notification"})
        reply = replies[str(store.scope.profile_dir.resolve())].pop(0)
        seed_messages(store, ref.session_id, {"role": "assistant", "content": reply})
        return reply

    monkeypatch.setattr("gateway.session_finite.execute_finite_admission", execute)
    alpha, beta = await _bot(alpha_home, replies, monkeypatch), await _bot(beta_home, replies, monkeypatch)
    try:
        yield SimpleNamespace(alpha=alpha, beta=beta)
    finally:
        alpha.db.close()
        beta.db.close()
        bot_mode_probe._reset_cache_for_tests()


async def _send(sender, recipient, body, monkeypatch, *, process_id):
    import asyncio

    from gateway.session_bot import deliver
    from bots import live_delivery as live
    from bots import dm_delivery as bot_mode_dm
    import tools.terminal_tool as terminal
    from tools.message_agent_tool import message_agent_tool

    loop = asyncio.get_running_loop()
    delivered = {}

    def authority_delivery(home, params):
        delivered.update(params)
        connection = recipient.sender
        future = asyncio.run_coroutine_threadsafe(deliver(connection, dict(params)), loop)
        return future.result(timeout=20)

    monkeypatch.setattr(live, "find_canonical_live_owner", lambda home: dict(
        profile_home=str(Path(home).resolve()), session_id=recipient.chat, canonical=True,
        lease_id="authority", live_session_id=recipient.chat))
    monkeypatch.setattr(live, "authority_delivery", authority_delivery)
    monkeypatch.setattr(terminal, "terminal_tool", lambda command, **kw: json.dumps(
        {"output": "started", "session_id": process_id}))
    monkeypatch.setattr(bot_mode_dm, "_dm_dir", lambda: sender.home)
    call_id = f"call_{process_id}"
    seed_messages(sender.db, sender.chat, {"role": "assistant", "content": "", "tool_calls": [{
        "id": call_id, "type": "function",
        "function": {"name": "message_agent", "arguments": json.dumps({"target": recipient.home.name, "message": body})}}]})
    ack = await asyncio.to_thread(message_agent_tool, recipient.home.name, body,
                                  agent=_Agent(sender.home, sender.chat))
    seed_messages(sender.db, sender.chat, {"role": "tool", "content": ack, "tool_call_id": call_id,
                                           "tool_name": "message_agent"})
    from tests.waiting import async_wait_until
    from bots.live_delivery import read_delivery_result
    delivery_id = json.loads(ack)["delivery_id"]
    await async_wait_until(lambda: (read_delivery_result(recipient.home, delivery_id) or {}).get("status") == "settled",
                           timeout=10, what="the recipient to settle the DM")
    monkeypatch.setattr(bot_mode_dm, "_LIVE_WAIT_SECONDS", 0.05)
    import contextlib
    import io
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        await asyncio.to_thread(bot_mode_dm._wait_live_dm, str(recipient.home), delivery_id, ledger_home=sender.home)
    from agent.completion_notices.rendering import format_process_notification
    seed_messages(sender.db, sender.chat, {"role": "user", "display_kind": "process_complete",
                                           "content": format_process_notification(
                                               {"type": "completion", "session_id": process_id, "command": "runner",
                                                "exit_code": 0, "output": out.getvalue()})})
    return json.loads(ack), delivered, out.getvalue()


async def _call(bot, method, **params):
    reply = await bot.reader.dispatch({"id": 1, "method": method, "params": params})
    assert "result" in reply, reply
    return reply["result"]


@pytest.mark.asyncio
async def test_both_directions_read_whole_from_each_side_with_links_that_survive_compression(pair, monkeypatch):
    alpha, beta = pair.alpha, pair.beta
    beta.replies.append("Revenue is up 4%.")
    ack, delivered, completion = await _send(alpha, beta, "How did Q3 go?", monkeypatch, process_id="proc_a1")
    assert delivered["message"] == "Message from 🤖 Alpha (@alpha): How did Q3 go?" + BOT_REPLY_RULE_SUFFIX
    assert set(ack) == {"status", "delivery_id", "to", "detail", "process_id", "reply_delivery", "target_state"}
    assert json.loads(completion) == {"reply": "Revenue is up 4%.", "status": "settled", "delivery_id": ack["delivery_id"],
                                        "outcome": "@beta answered."}
    alpha.replies.append("Thanks, noted.")
    await _send(beta, alpha, "Sharing the deck next.", monkeypatch, process_id="proc_b1")

    from gateway.session_bot import deliver
    await deliver(beta.sender, dict(delivered))

    [alpha_thread] = (await _call(alpha, "bot.thread.list"))["threads"]
    alpha_read = await _call(alpha, "bot.thread.read", thread_id=alpha_thread["thread_id"])
    expected = [("local:alpha", "How did Q3 go?"), ("local:beta", "Revenue is up 4%."),
                ("local:beta", "Sharing the deck next."), ("local:alpha", "Thanks, noted.")]
    assert [(m["sender_key"], m["text"]) for m in alpha_read["messages"]] == expected
    assert [m["status"] for m in alpha_read["messages"]] == ["answered"] * 4
    assert alpha_read["read_only"] is True and alpha_read["coverage"] == "both_sides"
    names = {p["key"]: (p["display_name"], p["is_self"], p["avatar"]["ui_meta"]) for p in alpha_read["participants"]}
    assert names == {"local:alpha": ("Alpha", True, {"shape": "cloud"}), "local:beta": ("Beta", False, {"shape": "cloud"})}
    assert alpha_thread["counterpart"]["display_name"] == "Beta" and alpha_thread["message_count"] == 4

    [beta_thread] = (await _call(beta, "bot.thread.list"))["threads"]
    beta_read = await _call(beta, "bot.thread.read", thread_id=beta_thread["thread_id"])
    assert [(m["sender_key"], m["text"]) for m in beta_read["messages"]] == expected

    links = await _call(alpha, "bot.thread.links", session_id=alpha.chat)
    [link] = links["links"]
    assert (link["kind"], link["count"], link["thread_id"]) == ("messaged", 4, alpha_thread["thread_id"])
    focused = await _call(alpha, "bot.thread.read", thread_id=link["thread_id"], focus=link["exchange_id"])
    assert focused["messages"][focused["focus_index"]]["text"] == "How did Q3 go?"
    rows = {row["message_uid"]: row for row in _rows(alpha.db, alpha.chat)}
    assert rows[link["anchor_uid"]]["role"] == "tool"
    covered = [rows[uid] for uid in link["covered_uids"]]
    assert {row["role"] for row in covered} == {"tool", "user", "assistant"}
    assert not any(row["role"] == "user" and not row["display_kind"] for row in covered)

    since = await _call(alpha, "bot.thread.read", thread_id=link["thread_id"], since_rev=alpha_read["rev"])
    assert since["messages"] == []
    child = _compress(alpha.db, alpha.chat)
    assert str(alpha.db.lineage.tip(alpha.chat)) == child
    after = await _call(alpha, "bot.thread.links", session_id=alpha.chat)
    assert [(lk["anchor_uid"], sorted(lk["covered_uids"])) for lk in after["links"]] == [
        (link["anchor_uid"], sorted(link["covered_uids"]))]



@pytest.mark.asyncio
async def test_a_human_turn_between_exchanges_keeps_two_entry_rows(pair, monkeypatch):
    alpha, beta = pair.alpha, pair.beta
    beta.replies.append("one")
    await _send(alpha, beta, "first", monkeypatch, process_id="proc_h1")
    seed_messages(alpha.db, alpha.chat, {"role": "user", "content": "what did beta say?"})
    beta.replies.append("two")
    await _send(alpha, beta, "second", monkeypatch, process_id="proc_h2")
    links = (await _call(alpha, "bot.thread.links", session_id=alpha.chat))["links"]
    assert [(lk["kind"], lk["count"]) for lk in links] == [("messaged", 2), ("messaged", 2)]


def _owner_turn(bot, text):
    import uuid
    seed_messages(bot.db, bot.chat, {"role": "user", "content": text, "platform_message_id": uuid.uuid4().hex},
                  {"role": "assistant", "content": f"re: {text}"})


@pytest.mark.asyncio
async def test_an_inbound_exchange_never_covers_the_owners_turns_after_it(pair, monkeypatch):
    alpha, beta = pair.alpha, pair.beta
    alpha.replies.append("pong")
    await _send(beta, alpha, "ping", monkeypatch, process_id="proc_i1")
    _owner_turn(alpha, "thanks")
    _owner_turn(alpha, "one more thing")
    [link] = (await _call(alpha, "bot.thread.links", session_id=alpha.chat))["links"]
    rows = _rows(alpha.db, alpha.chat)
    first_owner_turn = next(i for i, row in enumerate(rows) if row["content"] == "thanks")
    after_owner = {row["message_uid"] for row in rows[first_owner_turn:]}
    assert len(after_owner) == 4 and not after_owner & set(link["covered_uids"])


@pytest.mark.asyncio
async def test_inbound_exchanges_either_side_of_an_owner_turn_stay_separate_entries(pair, monkeypatch):
    alpha, beta = pair.alpha, pair.beta
    alpha.replies.append("pong")
    await _send(beta, alpha, "ping", monkeypatch, process_id="proc_i2")
    _owner_turn(alpha, "thanks")
    alpha.replies.append("pong again")
    await _send(beta, alpha, "ping again", monkeypatch, process_id="proc_i3")
    links = (await _call(alpha, "bot.thread.links", session_id=alpha.chat))["links"]
    owner_uid = next(row["message_uid"] for row in _rows(alpha.db, alpha.chat) if row["content"] == "thanks")
    assert len(links) == 2
    assert not any(owner_uid in link["covered_uids"] or owner_uid == link["anchor_uid"] for link in links)


@pytest.mark.asyncio
async def test_reads_are_profile_scoped_and_authorized(pair, monkeypatch):
    alpha, beta = pair.alpha, pair.beta
    beta.replies.append("ok")
    await _send(alpha, beta, "hi", monkeypatch, process_id="proc_s1")
    [thread] = (await _call(alpha, "bot.thread.list"))["threads"]
    unknown = await alpha.reader.dispatch({"id": 2, "method": "bot.thread.read",
                                           "params": {"thread_id": "bt_" + "0" * 20}})
    assert unknown["error"]["message"] == "not_found"
    mismatch = await alpha.reader.dispatch({"id": 3, "method": "bot.thread.read",
                                            "params": {"thread_id": thread["thread_id"], "profile": "beta"}})
    assert mismatch["error"]["message"] == "profile_mismatch"
    from gateway.session_controls import AuthorityConnection
    blind = AuthorityConnection(alpha.authority, object(), {"user_id": "uid:1000", "capabilities": ["session:submit"]})
    denied = await blind.dispatch({"id": 4, "method": "bot.thread.read", "params": {"thread_id": thread["thread_id"]}})
    assert denied["error"]["message"] == "permission_denied"
    bad = await alpha.reader.dispatch({"id": 5, "method": "bot.thread.read",
                                       "params": {"thread_id": thread["thread_id"], "focus": "out:" + "a" * 64,
                                                  "before": 3}})
    assert bad["error"]["message"] == "invalid_params"
    beta_rows = sqlite3.connect(beta.home / "state.db").execute(
        "SELECT DISTINCT direction FROM bot_thread_events").fetchall()
    alpha_rows = sqlite3.connect(alpha.home / "state.db").execute(
        "SELECT DISTINCT direction FROM bot_thread_events").fetchall()
    assert (alpha_rows, beta_rows) == ([("out",)], [("in",)])
    root_db = alpha.home.parent.parent / "state.db"
    assert not root_db.exists() or not sqlite3.connect(root_db).execute(
        "SELECT name FROM sqlite_master WHERE name = 'bot_thread_events'").fetchall()
    wire = json.dumps(await _call(alpha, "bot.thread.read", thread_id=thread["thread_id"]))
    for leak in ("counterpart_json", "anchor_session_id", "delivery_id", str(alpha.home)):
        assert leak not in wire


def _rows(store, session_id):
    conn = sqlite3.connect(store_location(store.scope))
    conn.row_factory = sqlite3.Row
    try:
        return [dict(row) for row in conn.execute(
            "SELECT id, role, content, display_kind, message_uid FROM messages WHERE session_id = ? ORDER BY id",
            (session_id,))]
    finally:
        conn.close()


def _compress(store, session_id):
    child = session_id + "-c1"
    store.lineage.publish_compression_child(
        session_id, CompressionChild(session_id=child, source="cli"),
        [NewMessage.from_live(row) for row in transcript_rows(store, session_id)], require_compression_lease=False)
    return child
