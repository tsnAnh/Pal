import asyncio
import re
import time
from pathlib import Path

import perf_common
from perf_common import BOT_CHAT_TITLE, PROFILE_SIZES

REAP_SETTLE_SECONDS = 25
NO_DEFLATE_REPEATS = 8
OPEN_RPCS = ("runtime.describe", "client.capabilities", "session.list", "session.resume", "bot.thread.links", "session.timeline")
SERIAL_OPEN_RPCS = ("runtime.describe", "client.capabilities", "session.list", "session.resume", "bot.thread.links")
TIMELINE_CAPABILITY = "session-timeline-v1"
TIMELINE_RESUME_LIMIT_PARAM = "timeline_limit"
OMIT_MESSAGES_PARAM = "omit_messages"
TIMELINE_METHOD = "session.timeline"
TIMELINE_BEFORE_PARAM = "before"
TIMELINE_LIMIT_PARAM = "limit"
PAGING_FIRST_PAGE = 40
PAGING_OLDER_PAGE = 40
IMAGE_URI = re.compile(r"data:image/[a-z]+;base64,[A-Za-z0-9+/=]+")


def require_timeline(capabilities):
    if TIMELINE_CAPABILITY not in capabilities:
        raise RuntimeError(f"the gateway does not advertise {TIMELINE_CAPABILITY}: the app would take its legacy full-history path, which this harness does not measure")


def resume_params(profile, stored):
    return {"profile": profile, "session_id": stored, TIMELINE_RESUME_LIMIT_PARAM: PAGING_FIRST_PAGE, OMIT_MESSAGES_PARAM: True}


def older_params(profile, session_id, cursor):
    return {"profile": profile, "session_id": session_id, TIMELINE_LIMIT_PARAM: PAGING_OLDER_PAGE, TIMELINE_BEFORE_PARAM: cursor}


def capabilities_of(described):
    return described.get("result", {}).get("capabilities", [])


def image_bytes_in(text):
    return sum(len(match) for match in IMAGE_URI.findall(text))


async def timed_connect(client, gateway, compression="deflate"):
    started = time.perf_counter()
    url, protocols = gateway.socket_url_and_protocols()
    minted = time.perf_counter()
    socket = await client.websockets.connect(url, subprotocols=protocols, max_size=None, compression=compression)
    rpc = perf_common.TimedRpc(socket)
    await asyncio.wait_for(socket.recv(), 30)
    ready = time.perf_counter()
    return socket, rpc, {"login_and_ticket_ms": (minted - started) * 1000, "dial_ms": (ready - minted) * 1000}


async def open_chat_rpcs(rpc, profile, resumes):
    rows = {}
    rows["runtime.describe"] = await rpc.call("runtime.describe", {})
    require_timeline(capabilities_of(rows["runtime.describe"]))
    rows["client.capabilities"] = await rpc.call("client.capabilities", {"server_requests": True})
    listed = await rpc.call("session.list", {"profile": profile, "title": BOT_CHAT_TITLE, "include_hidden": True})
    row = listed["result"]["sessions"][0]
    stored = row.get("resolved_id") or row["session_id"]
    rows["session.list"] = listed
    resumed = []
    for _ in range(resumes):
        resumed.append(await rpc.call("session.resume", resume_params(profile, stored)))
    rows["session.resume"] = resumed[0]
    rows["session.resume.repeat"] = resumed[1:]
    runtime_id = resumed[0]["result"]["session_id"]
    rows["bot.thread.links"] = await rpc.call("bot.thread.links", {"profile": profile, "session_id": runtime_id, "limit": 200})
    cursor = resumed[0]["result"]["timeline"]["older"]
    rows[TIMELINE_METHOD] = await rpc.call(TIMELINE_METHOD, older_params(profile, runtime_id, cursor))
    return rows


def record_open(store, profile, rows, first_in_process):
    cold = "cold_first" if first_in_process else "cold"
    for name in OPEN_RPCS:
        store.setdefault((profile, name, cold), []).append(rows[name])
    store.setdefault((profile, "open_chain", cold), []).append(chain_sample(rows))
    for sample in rows["session.resume.repeat"]:
        store.setdefault((profile, "session.resume", "warm"), []).append(sample)


def chain_sample(rows):
    samples = [rows[name] for name in SERIAL_OPEN_RPCS]
    return {"wall_ms": sum(sample["wall_ms"] for sample in samples), "bytes": sum(sample["bytes"] for sample in samples),
            "deflated_bytes": sum(sample["deflated_bytes"] for sample in samples)}


async def measure_without_compression(client, gateway, store, repeats):
    socket, rpc, _ = await timed_connect(client, gateway, compression=None)
    try:
        require_timeline(capabilities_of(await rpc.call("runtime.describe", {})))
        stored = {}
        for profile in PROFILE_SIZES:
            listed = await rpc.call("session.list", {"profile": profile, "title": BOT_CHAT_TITLE, "include_hidden": True})
            row = listed["result"]["sessions"][0]
            stored[profile] = row.get("resolved_id") or row["session_id"]
            await rpc.call("session.resume", resume_params(profile, stored[profile]))
        for repeat in range(repeats):
            order = list(PROFILE_SIZES) if repeat % 2 == 0 else list(PROFILE_SIZES)[::-1]
            for profile in order:
                sample = await rpc.call("session.resume", resume_params(profile, stored[profile]))
                store.setdefault((profile, "session.resume", "warm_no_deflate"), []).append(sample)
    finally:
        await socket.close()


async def measure(runs, resumes_per_open, fixture_dir):
    client = perf_common.load_gateway_client()
    target = perf_common.target_from_environment()
    gateway = client.Gateway(target["base_url"], target["username"], target["password"])
    store = {}
    connects = []
    profiles = list(PROFILE_SIZES)
    for run in range(runs):
        await asyncio.sleep(REAP_SETTLE_SECONDS)
        socket, rpc, connect = await timed_connect(client, gateway)
        connects.append(connect)
        try:
            order = profiles if run % 2 == 0 else profiles[::-1]
            for profile in order:
                rows = await open_chat_rpcs(rpc, profile, resumes_per_open)
                record_open(store, profile, rows, first_in_process=run == 0)
                if run == 0:
                    (fixture_dir / f"resume-{profile}-{PROFILE_SIZES[profile]}.frame.json").write_text(rows["session.resume"]["text"])
                    (fixture_dir / f"older-{profile}-{PROFILE_SIZES[profile]}.frame.json").write_text(rows[TIMELINE_METHOD]["text"])
        finally:
            await socket.close()
    await measure_without_compression(client, gateway, store, NO_DEFLATE_REPEATS)
    return store, connects


def summarize_store(store):
    result = {}
    for (profile, method, state), samples in sorted(store.items()):
        wall = perf_common.summarize([sample["wall_ms"] for sample in samples])
        size = perf_common.summarize([sample["bytes"] for sample in samples])
        entry = {"profile": profile, "rows": PROFILE_SIZES[profile], "method": method, "state": state, "wall_ms": wall, "bytes": size}
        entry["deflated_bytes"] = perf_common.summarize([sample["deflated_bytes"] for sample in samples])
        if method == "session.resume":
            payload = samples[0]["result"]
            entry["timeline_entries"] = len(payload["timeline"]["entries"])
            entry["messages_omitted"] = payload.get("messages_omitted")
            entry["inline_image_bytes"] = image_bytes_in(samples[0]["text"])
        if method == TIMELINE_METHOD:
            entry["timeline_entries"] = len(samples[0]["result"]["entries"])
        result[f"{profile}:{method}:{state}"] = entry
    return result


def run(runs, resumes_per_open, fixture_dir):
    fixture_dir.mkdir(parents=True, exist_ok=True)
    store, connects = asyncio.run(measure(runs, resumes_per_open, fixture_dir))
    describe = store.get((next(iter(PROFILE_SIZES)), "runtime.describe", "cold"), [{}])[0]
    return {
        "capabilities": capabilities_of(describe),
        "runs": runs,
        "reap_settle_seconds": REAP_SETTLE_SECONDS,
        "rpcs": summarize_store(store),
        "connect_login_and_ticket_ms": perf_common.summarize([c["login_and_ticket_ms"] for c in connects]),
        "connect_dial_ms": perf_common.summarize([c["dial_ms"] for c in connects]),
    }
