import asyncio
import json
import os
import time
import uuid
from pathlib import Path

import perf_backend
import perf_common
from perf_common import BOT_CHAT_TITLE

TURN_TIMEOUT_SECONDS = 60
CALL_TIMEOUT_SECONDS = 30
TURN_EVENTS = ("message.start", "message.delta", "message.complete")
TURN_MARKS = ("submit_ack_ms", "start_ms", "llm_request_ms", "first_delta_ms", "complete_ms")
POST_TURN_MARKS = ("post_turn_timeline_ms", "post_turn_timeline_cached_ms", "post_turn_links_ms")


def stub_log_path():
    return Path(os.environ["HERMES_IOS_E2E_STUB_LOG"])  # health: allow HX002 -- sandbox stub-LLM request log of the throwaway e2e gateway, handed over by verify-ios launch


def stub_requests_between(log_path, begin, end):
    rows = [json.loads(line) for line in log_path.read_text().splitlines() if line]
    return [row for row in rows if begin <= row["ts"] <= end]


class Session:
    def __init__(self, socket):
        self.socket = socket
        self.events = asyncio.Queue()
        self.pending = {}
        self.counter = 0
        self.pump_task = asyncio.create_task(self.pump())

    async def pump(self):
        async for raw in self.socket:
            frame = json.loads(raw)
            received = time.time()
            if frame.get("id") in self.pending:
                self.pending.pop(frame["id"]).set_result(frame)
            elif frame.get("method") == "event":
                await self.events.put((received, frame["params"]))

    async def call(self, method, params):
        self.counter += 1
        future = asyncio.get_running_loop().create_future()
        self.pending[self.counter] = future
        started = time.perf_counter()
        await self.socket.send(json.dumps({"jsonrpc": "2.0", "id": self.counter, "method": method, "params": params}))
        frame = await asyncio.wait_for(future, CALL_TIMEOUT_SECONDS)
        elapsed_ms = (time.perf_counter() - started) * 1000
        if "error" in frame:
            raise RuntimeError(f"{method}: {json.dumps(frame['error'])[:300]}")
        return frame["result"], elapsed_ms

    def drain_events(self):
        while not self.events.empty():
            self.events.get_nowait()

    async def turn_events(self, session_id, started):
        marks = {}
        deadline = time.time() + TURN_TIMEOUT_SECONDS
        while "complete_ms" not in marks:
            remaining = deadline - time.time()
            if remaining <= 0:
                raise RuntimeError(f"no message.complete within {TURN_TIMEOUT_SECONDS}s; marks so far {marks}")
            received, event = await asyncio.wait_for(self.events.get(), remaining)
            kind = event.get("type")
            if event.get("session_id") != session_id or kind not in TURN_EVENTS:
                continue
            key = {"message.start": "start_ms", "message.delta": "first_delta_ms", "message.complete": "complete_ms"}[kind]
            marks.setdefault(key, (received - started) * 1000)
            if kind == "message.complete":
                marks["completed_at"] = received
        return marks


async def one_turn(session, profile, session_id, label):
    session.drain_events()
    submitted = time.time()
    admission, ack_ms = await session.call("prompt.submit", {
        "profile": profile, "session_id": session_id, "text": f"perf ping {label}", "submission_id": str(uuid.uuid4()),
        "clarify_batch": True,
    })
    marks = await session.turn_events(session_id, submitted)
    requests = stub_requests_between(stub_log_path(), submitted, marks.pop("completed_at"))
    if not requests:
        raise RuntimeError(f"the stub LLM logged no request for turn {label}; the turn did not reach the model")
    record = {"label": label, "status": admission.get("status"), "submit_ack_ms": ack_ms, **marks,
              "llm_request_ms": (requests[0]["ts"] - submitted) * 1000, "llm_requests": len(requests)}
    page, record["post_turn_timeline_ms"] = await session.call(
        perf_backend.TIMELINE_METHOD, {"profile": profile, "session_id": session_id, perf_backend.TIMELINE_LIMIT_PARAM: perf_backend.PAGING_FIRST_PAGE})
    record["revision"] = page["revision"]
    _, record["post_turn_timeline_cached_ms"] = await session.call(
        perf_backend.TIMELINE_METHOD, {"profile": profile, "session_id": session_id, perf_backend.TIMELINE_LIMIT_PARAM: perf_backend.PAGING_FIRST_PAGE})
    _, record["post_turn_links_ms"] = await session.call("bot.thread.links", {"profile": profile, "session_id": session_id, "limit": 200})
    return record


async def measure(client, gateway, profile, rounds):
    url, protocols = gateway.socket_url_and_protocols()
    async with client.websockets.connect(url, subprotocols=protocols, max_size=None) as socket:
        session = Session(socket)
        await session.events.get()
        described, _ = await session.call("runtime.describe", {})
        perf_backend.require_timeline(described.get("capabilities", []))
        await session.call("client.capabilities", {"server_requests": True})
        listed, _ = await session.call("session.list", {"profile": profile, "title": BOT_CHAT_TITLE, "include_hidden": True})
        row = listed["sessions"][0]
        stored = row.get("resolved_id") or row["session_id"]
        resumed, _ = await session.call("session.resume", perf_backend.resume_params(profile, stored))
        records = [await one_turn(session, profile, resumed["session_id"], f"{profile}-{index}") for index in range(rounds)]
        session.pump_task.cancel()
    return {"rows_before": perf_common.PROFILE_SIZES[profile], "revision_before": resumed["timeline"]["revision"], "records": records}


def summarize(entry):
    records = entry["records"]
    warm = records[1:]
    summary = {metric: perf_common.summarize([row[metric] for row in warm]) for metric in TURN_MARKS + POST_TURN_MARKS}
    summary["cold"] = records[0]
    summary["revision_changed_each_turn"] = all(row["revision"] != entry["revision_before"] for row in records)
    summary["llm_requests_per_turn"] = sorted({row["llm_requests"] for row in warm})
    return summary


def run(rounds):
    client = perf_common.load_gateway_client()
    target = perf_common.target_from_environment()
    gateway = client.Gateway(target["base_url"], target["username"], target["password"])
    results = {}
    for profile in perf_common.PROFILE_SIZES:
        entry = asyncio.run(measure(client, gateway, profile, rounds))
        results[profile] = {**entry, "summary": summarize(entry)}
    return results
