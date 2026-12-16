from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
import time
from pathlib import Path

from hermes_cli.config import atomic_config_write
from hermes_cli.sqlite_safe_read import connect_tracked
from hermes_cli.profile_provision import ProfileCreateRequest, provision_profile
from persistence.conversation.messages import NewMessage
from persistence.conversation.sessions import NewSession
from persistence_assembly import Persistence, open_persistence, profile_scope

POLICY_PREFIX = "gateway.local_policy.v1:"
RESULT_PREFIX = "gateway.admission.result.v1."
SESSION_SOURCES = ("cli", "tui", "api_server")
ADMISSION_SHARE = 0.7
SCAN_REPEATS = 20
OPEN_SESSIONS = 3


def profile_names(total: int) -> list[str]:
    return [f"bench-{index:02d}" for index in range(1, total)]


def base_config(llm_port: int) -> dict:
    return {
        "model": {"default": "bench-model", "provider": "custom", "base_url": f"http://127.0.0.1:{llm_port}/v1"},
        "approvals": {"mode": "off"},
        "onboarding": {"run": False},
        "telemetry": {"shared_metrics": {"enabled": False, "send": False, "offer_version": 2}},
    }


def meta_value(rng: random.Random, session_id: str, ended_id: str, size: int) -> str:
    body = {"session_id": session_id, "entry": {"session_id": ended_id},
            "request_id": f"{rng.getrandbits(64):016x}", "payload": ""}
    room = max(0, size - len(json.dumps(body)))
    body["payload"] = "".join(rng.choices("0123456789abcdef", k=room))
    return json.dumps(body)


def meta_rows(count: int, value_bytes: int, ended: list[str], rng: random.Random) -> list[tuple[str, str]]:
    rows = []
    for index in range(count):
        session_id = f"seed-{rng.getrandbits(48):012x}-{index}"
        if rng.random() < ADMISSION_SHARE:
            key = RESULT_PREFIX + hashlib.sha256(session_id.encode()).hexdigest()[:32]
        else:
            key = POLICY_PREFIX + session_id
        rows.append((key, meta_value(rng, session_id, ended[index % len(ended)], value_bytes)))
    return rows


def insert_meta_rows(home: Path, rows: list[tuple[str, str]]) -> None:
    conn = connect_tracked(home / "state.db", tracking_path=home / "state.db")
    try:
        with conn:
            conn.executemany("INSERT OR REPLACE INTO state_meta (key, value) VALUES (?, ?)", rows)
    finally:
        conn.close()


def seed_sessions(store: Persistence, profile: str, sessions: int, messages: int, rng: random.Random) -> list[str]:
    now = time.time()
    ended = []
    for index in range(sessions):
        session_id = f"{profile}-{index:04d}-{rng.getrandbits(32):08x}"
        store.sessions.create(NewSession(
            session_id=session_id, source=SESSION_SOURCES[index % len(SESSION_SOURCES)], model="bench-model"))
        for turn in range(messages):
            role = "user" if turn % 2 == 0 else "assistant"
            store.messages.append(session_id, NewMessage(
                role=role, content=f"{profile} message {turn} " + "lorem ipsum " * 20,
                timestamp=now - (sessions - index) * 3600 + turn))
        if index < sessions - OPEN_SESSIONS:
            store.sessions.end(session_id, "user_exit")
            ended.append(session_id)
    return ended


def seed_state_db(home: Path, profile: str, args: argparse.Namespace, rows: int) -> None:
    rng = random.Random(f"{args.seed}:{profile}")
    store = open_persistence(profile_scope(home=home), eager=True)
    try:
        ended = seed_sessions(store, profile, args.sessions, args.messages, rng)
    finally:
        store.close()
    insert_meta_rows(home, meta_rows(rows, args.meta_value_bytes, ended, rng))


def meta_scan_ms(home: Path) -> float:
    conn = connect_tracked(f"file:{home / 'state.db'}?mode=ro", tracking_path=home / "state.db", uri=True)
    try:
        sql = "SELECT key, value FROM state_meta WHERE key LIKE ? ESCAPE '\\'"
        samples = []
        for _ in range(SCAN_REPEATS):
            started = time.perf_counter()
            conn.execute(sql, ("loop:%",)).fetchall()
            samples.append((time.perf_counter() - started) * 1000)
    finally:
        conn.close()
    return round(sorted(samples)[len(samples) // 2], 2)


def seed(args: argparse.Namespace) -> dict:
    homes = {"default": Path(args.hermes_home)}
    for name in profile_names(args.profiles):
        result = provision_profile(ProfileCreateRequest(name=name, alias=False, mirror_credentials=False))
        if result.warnings:
            print(f"profile {name}: {result.warnings}", file=sys.stderr)
        homes[name] = result.path
    config = base_config(args.llm_port)
    for name, home in homes.items():
        (home / ".env").write_text("OPENAI_API_KEY=bench-inert-key\n", encoding="utf-8")
        atomic_config_write(home / "config.yaml", config)
        seed_state_db(home, name, args, args.heavy_meta_rows if name == "default" else args.meta_rows)
    named = profile_names(args.profiles)
    return {
        "profiles": len(homes),
        "meta_scan_ms_default": meta_scan_ms(homes["default"]),
        "meta_scan_ms_named": meta_scan_ms(homes[named[0]]) if named else None,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    parser.add_argument("--hermes-home", required=True)
    parser.add_argument("--profiles", type=int, required=True)
    parser.add_argument("--sessions", type=int, required=True)
    parser.add_argument("--messages", type=int, required=True)
    parser.add_argument("--meta-rows", type=int, required=True)
    parser.add_argument("--heavy-meta-rows", type=int, required=True)
    parser.add_argument("--meta-value-bytes", type=int, required=True)
    parser.add_argument("--llm-port", type=int, required=True)
    parser.add_argument("--seed", default="gateway-idle-bench")
    return parser


def main(argv: list[str] | None = None) -> None:
    print(json.dumps(seed(build_parser().parse_args(argv))))


if __name__ == "__main__":
    main()
