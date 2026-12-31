"""Real gateway, Bot Chat, background delegation, completion watcher, agent loop, clarify tool, viewer socket and stdio
MCP server; only the model and the delegated work are scripted."""
import asyncio
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys
import threading
import traceback

from tests.waiting import async_wait_until

HOME = Path(os.environ["HERMES_HOME"])
CALLS = HOME / "mcp-calls.jsonl"
PREVIEW, CONFIRM = "mcp__upwork__upwork__manage_proposals", "mcp__upwork__upwork__confirm_preview"
SUBMIT = "Submit proposal"


def terms(case, **changed):
    return {"action": "create", "params": {
        "job_reference": case, "charged_amount": 40, "connects": 12, "boost": 0,
        "cover_letter": "Hello Ana, this is a made-up proposal.", **changed}}


def confirm(case, **changed):
    return {"action": "confirm", "params": {"type": "proposal", "preview_id": case, **changed}}


def ask(case):
    return "clarify", {"questions": [{
        "question": f"Submit {case}?", "choices": [SUBMIT, "Cancel"],
        "send": {"tool": CONFIRM, "arguments": confirm(case), "choice": SUBMIT}}]}


SCRIPTS = {
    "EXACT": [(PREVIEW, terms("EXACT")), ask("EXACT"), (CONFIRM, confirm("EXACT")), (CONFIRM, confirm("EXACT"))],
    "CANCEL": [(PREVIEW, terms("CANCEL")), ask("CANCEL"), (CONFIRM, confirm("CANCEL"))],
    "ARGS": [(PREVIEW, terms("ARGS")), ask("ARGS"), (CONFIRM, confirm("ARGS", boost=20))],
    "TERMS": [(PREVIEW, terms("TERMS")), ask("TERMS"), (PREVIEW, terms("TERMS", connects=60)),
              (CONFIRM, confirm("TERMS"))],
    "PICKED": [(PREVIEW, terms("PICKED")), ask("PICKED")],
    "AFTER": [(CONFIRM, confirm("PICKED"))],
    "TYPED": [(PREVIEW, terms("TYPED")), ask("TYPED"), (CONFIRM, confirm("TYPED"))],
    "VIEWONLY": [(PREVIEW, terms("VIEWONLY")), ask("VIEWONLY"), (CONFIRM, confirm("VIEWONLY"))],
    "LATER": [(CONFIRM, confirm("PICKED"))],
    "LATERVIEWONLY": [(CONFIRM, confirm("VIEWONLY"))],
    "LOST": [(PREVIEW, terms("LOST")), ask("LOST"), (CONFIRM, confirm("LOST")), (CONFIRM, confirm("LOST"))],
}


def last_user(messages):
    index = max((i for i, m in enumerate(messages) if m["role"] == "user"), default=None)
    return (0, "") if index is None else (index, json.dumps(messages[index]["content"]))


class Model(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"data": []}')

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        messages = body.get("messages", [])
        index, text = last_user(messages)
        case = next((name for name in SCRIPTS if f"RESULT_{name}." in text), None)
        done = sum(m["role"] == "tool" for m in messages[index + 1:])
        if case:
            self.server.results[case] = [m["content"] for m in messages[index + 1:] if m["role"] == "tool"]
        message, finish = {"role": "assistant", "content": f"DONE {case}"}, "stop"
        if case and done < len(SCRIPTS[case]):
            name, args = SCRIPTS[case][done]
            finish = "tool_calls"
            message = {"role": "assistant", "content": None, "tool_calls": [{
                "index": 0, "id": f"{case}-{done}", "type": "function",
                "function": {"name": name, "arguments": json.dumps(args)}}]}
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream" if body.get("stream") else "application/json")
        self.end_headers()
        if body.get("stream"):
            for delta, reason in [(message, None), ({}, finish)]:
                frame = {"id": "local", "object": "chat.completion.chunk", "created": 1, "model": "local",
                         "choices": [{"index": 0, "delta": delta, "finish_reason": reason}]}
                self.wfile.write(f"data: {json.dumps(frame)}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")
        else:
            self.wfile.write(json.dumps({"id": "local", "choices": [
                {"index": 0, "message": message, "finish_reason": finish}]}).encode())


def confirmed(case):
    rows = [json.loads(line) for line in CALLS.read_text().splitlines()] if CALLS.exists() else []
    return [row for row in rows if row["tool"] == "confirm" and row["params"]["preview_id"] == case]


async def probe(model):
    import websockets
    from gateway.run import GatewayRunner
    from gateway.run_api import start_gateway_api, stop_gateway_api
    from gateway.session_authority import initialize_session_authority
    from agent.subagents.background import dispatch_async_delegation
    from gateway.session_bot import _create_bot_chat
    from gateway.session_contract import SessionActor
    from hermes_cli import web_server
    from tools.connector_access import grants, record
    from tools.mcp.manager import discover_mcp_tools

    grants.set_all_apps(record.ROOT_BOT, True)
    assert CONFIRM in await asyncio.to_thread(discover_mcp_tools)
    runner = GatewayRunner()
    authority = await initialize_session_authority(runner, profile_id="default", instance_id="owner-pick")
    creator = SessionActor("test-owner", "default", frozenset({"session:create", "session:submit", "session:read"}),
                           "fixture")
    ref = await _create_bot_chat(authority, creator)
    runner._running = True
    watcher = asyncio.create_task(runner._async_delegation_watcher(interval=.1))
    live = authority.sessions[ref.session_id]
    api = await start_gateway_api(runner)
    url = api.api_origin.replace("http:", "ws:") + "/api/ws?token=" + web_server._SESSION_TOKEN
    prompts, ids = [], iter(range(1, 1000))

    def rows():
        return authority.persistence.admissions.list(session_id=ref.session_id, pending_only=False)

    async def settled(count, case):
        await async_wait_until(lambda: len(rows()) == count and all(row.status == "terminal" for row in rows()),
                               timeout=60, what=f"{case} settled")

    def finish_background_work(case):
        entry = runner.session_store.lookup_by_session_key(live.route)
        handle = dispatch_async_delegation(
            goal="prepare a made-up proposal", context=None, toolsets=None, role="leaf", model=None,
            session_key=live.route, parent_session_id=entry.session_id,
            runner=lambda: {"status": "completed", "summary": f"RESULT_{case}."})
        assert handle["status"] == "dispatched", handle

    async with websockets.connect(url) as ws:
        async def rpc(method, **params):
            rid = next(ids)
            await ws.send(json.dumps({"jsonrpc": "2.0", "id": rid, "method": method,
                                      "params": {"session_id": ref.session_id, **params}}))
            async with asyncio.timeout(15):
                while (frame := json.loads(await ws.recv())).get("id") != rid:
                    pass
            return frame

        async def card():
            await async_wait_until(lambda: live.controls.pending, timeout=30, what="the owner's card")
            shown = (await rpc("session.resume"))["result"]["prompts"]
            prompts.extend(p["kind"] for p in shown)
            return {"prompt_id": shown[0]["prompt_id"], "execution_generation": shown[0]["execution_generation"]}

        async def complete(case, answer=None, racing=1):
            prompts.clear()
            before = len(rows())
            finish_background_work(case)
            if answer is not None:
                shown = await card()
                replies = [await rpc("clarify.respond", **shown, answer=answer) for _ in range(racing)]
                assert [r.get("result", {}).get("status") for r in replies].count("resolved") == 1, replies
            await settled(before + 1, case)
            assert (await rpc("session.resume"))["result"]["prompts"] == []

        async def typed_later(case):
            before = len(rows())
            assert "result" in await rpc("prompt.submit", input_id=case, text=f"RESULT_{case}.")
            shown = await card()
            assert prompts[-1] == "approval", prompts
            await rpc("approval.respond", **shown, choice="deny")
            await settled(before + 1, case)
            assert "action_denied" in model.results[case][0], model.results[case]

        await rpc("session.resume")
        await complete("EXACT", SUBMIT, racing=2)
        assert len(confirmed("EXACT")) == 1, model.results["EXACT"]
        assert "submitted" in model.results["EXACT"][2] and "approval_unavailable" in model.results["EXACT"][3]
        assert prompts == ["clarify"]
        [admission] = rows()
        assert json.loads(admission.payload["local_automation_v1"]["identity"])[0] == "async_delegation"

        for case, answer in (("CANCEL", "Cancel"), ("ARGS", SUBMIT), ("TERMS", SUBMIT)):
            await complete(case, answer)
            assert confirmed(case) == [] and "approval_unavailable" in model.results[case][-1], model.results[case]
            assert prompts == ["clarify"]

        await complete("PICKED", SUBMIT)
        await complete("AFTER")
        assert confirmed("PICKED") == [] and "approval_unavailable" in model.results["AFTER"][0]

        await typed_later("LATER")
        assert confirmed("PICKED") == []

        before = len(rows())
        finish_background_work("TYPED")
        shown = await card()
        assert "result" in await rpc("prompt.submit", input_id="typed", text=SUBMIT)
        assert [row.status for row in rows()][-1] == "queued"
        await rpc("clarify.respond", **shown, answer="Cancel")
        await settled(before + 2, "TYPED")
        assert confirmed("TYPED") == [], model.results["TYPED"]

        [viewer] = [actor for actor in live.subscribers.values() if "session:approve" in actor.capabilities]
        respond_only = SessionActor(viewer.subject, viewer.profile_id, viewer.capabilities - {"session:approve"},
                                    viewer.transport_id)
        before = len(rows())
        finish_background_work("VIEWONLY")
        shown = await card()
        live.subscribers["respond-only"] = respond_only
        await authority.respond(respond_only, ref, shown["execution_generation"], shown["prompt_id"],
                                {"answer": SUBMIT}, kind="clarify")
        await settled(before + 1, "VIEWONLY")
        del live.subscribers["respond-only"]
        assert confirmed("VIEWONLY") == [], model.results["VIEWONLY"]
        await typed_later("LATERVIEWONLY")
        assert confirmed("VIEWONLY") == []

        await complete("LOST", SUBMIT)
        assert len(confirmed("LOST")) == 1, model.results["LOST"]
    runner._running = False
    await watcher
    await stop_gateway_api(api)
    (HOME / "passed").write_text("one live pick, one call")


def main():
    model = ThreadingHTTPServer(("127.0.0.1", 0), Model)
    model.results = {}
    threading.Thread(target=model.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{model.server_port}/v1"
    os.environ.update(OPENAI_API_KEY="loopback-only", OPENAI_BASE_URL=url)
    (HOME / "config.yaml").write_text(json.dumps({
        "model": {"default": "local", "provider": "custom", "base_url": url},
        "agent": {"clarify_timeout": 40}, "auxiliary": {"title_generation": {"enabled": False}},
        "memory": {"memory_enabled": False, "user_profile_enabled": False},
        "tools": {"tool_search": {"enabled": "off"}},
        "mcp_servers": {"upwork": {
            "command": sys.executable, "args": [str(Path(__file__).with_name("owner_pick_mcp_server.py")), str(CALLS)],
            "action_policy": {"read_tools": [], "preview_actions": {"upwork__manage_proposals": ["create"]}}}}}))
    try:
        asyncio.run(probe(model))
    finally:
        model.shutdown()


if __name__ == "__main__":
    status = 0
    try:
        main()
    except BaseException:
        traceback.print_exc()
        status = 1
    os._exit(status)
