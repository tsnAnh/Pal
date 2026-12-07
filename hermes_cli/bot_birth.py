"""A new bot's birth, run as the new profile: its routines, then its first turn.

``hermes bot create`` starts ``python -m hermes_cli.bot_birth`` bound to the new profile's home and
reads one JSON line back. The first turn is the app's own opening: a hidden turn in the profile's
Bot Chat carrying ``agent.bot_opening.birth_notice``, so a bot made on any surface greets its owner
the same way, and the reply proves the bot runs. A Bot Chat that already holds messages is left alone.
"""
from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path

from hermes_cli._startup_fast import project_root_str
from tools.environments.local import build_subprocess_env

BOT_CHAT_TITLE = "Bot Chat"
BIRTH_TIMEOUT_SECONDS = 180
_CLARIFY_BLOCKED = 3
_ERROR_TAIL = 600


class BirthError(RuntimeError):
    pass


@dataclass(frozen=True)
class Birth:
    routines: int
    first_turn: str


def _create_routines(name: str, routines: list[list[str]]) -> int:
    from tools.cronjob_tools import cronjob

    target = f"bot-chat:{name}"
    for schedule, prompt in routines:
        result = json.loads(cronjob(
            action="create", schedule=schedule, prompt=prompt, deliver=target, failure_deliver=target))
        if not result.get("success"):
            raise BirthError(f"routine '{schedule}' was refused: {result.get('error', 'unknown error')}")
    return len(routines)


async def _bot_chat(client):
    listed = await client.rpc("session.list", title=BOT_CHAT_TITLE, include_hidden=True)
    row = next((r for r in listed.get("sessions", []) if r.get("title") == BOT_CHAT_TITLE), None)
    if row is None:
        sources = (await client.rpc("runtime.describe")).get("session_create", {}).get("sources", [])
        return await client.rpc(
            "session.create", title=BOT_CHAT_TITLE, hidden=True, request_id=uuid.uuid4().hex,
            source="ios" if "ios" in sources else "gui")
    if row.get("message_count"):
        return None
    return await client.rpc("session.resume", session_id=row.get("resolved_id") or row["session_id"])


async def _first_turn(language: str | None) -> str:
    from agent.bot_opening import birth_notice
    from hermes_cli.gateway_chat_view import GatewayChatView
    from hermes_cli.gateway_client import connect_gateway

    async with connect_gateway() as client:
        snapshot = await _bot_chat(client)
        if snapshot is None:
            return "already"
        view = GatewayChatView(client, snapshot, quiet=True)
        view.display_kind = "hidden"
        code = await view.run(birth_notice(language), oneshot=True)
        if code == _CLARIFY_BLOCKED and view.prompts:
            return "waiting"
        if code != 0:
            raise BirthError(f"the first turn ended with exit code {code}")
        return "greeted"


def _child(request: dict) -> Birth:
    routines = _create_routines(request["name"], request["routines"]) if request["routines"] else 0
    first_turn = asyncio.run(_first_turn(request["language"])) if request["verify"] else "skipped"
    return Birth(routines, first_turn)


def main() -> int:
    try:
        birth = _child(json.loads(sys.stdin.read()))
    except Exception as exc:  # health: allow BLE001 -- process boundary: any failure becomes the one line the parent reports
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps({"routines": birth.routines, "first_turn": birth.first_turn}))
    return 0


def _failure_text(done: subprocess.CompletedProcess) -> str:
    from hermes_cli.profile_provision import redact_create_text

    lines = [line for line in f"{done.stdout}\n{done.stderr}".splitlines() if line.strip()]
    return redact_create_text("\n".join(lines[-4:]))[-_ERROR_TAIL:] or "no output"


def run_birth(profile_dir: Path, *, language: str | None, routines: list[tuple[str, str]], verify: bool) -> Birth:
    if not routines and not verify:
        return Birth(0, "skipped")
    env = build_subprocess_env(
        scrub_secrets=False, inherit_profile_home=False, extra={"HERMES_HOME": str(profile_dir)})
    env.pop("HERMES_TUI_GATEWAY_URL", None)
    request = {"name": profile_dir.name, "language": language, "verify": verify,
               "routines": [list(routine) for routine in routines]}
    try:
        done = subprocess.run(
            [sys.executable, "-m", "hermes_cli.bot_birth"], input=json.dumps(request), env=env,
            cwd=project_root_str(), capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=BIRTH_TIMEOUT_SECONDS, check=False)
    except subprocess.TimeoutExpired as exc:
        raise BirthError(f"the new bot did not answer within {BIRTH_TIMEOUT_SECONDS} seconds") from exc
    if done.returncode != 0:
        raise BirthError(f"the new bot could not start: {_failure_text(done)} (--no-verify skips this check)")
    try:
        report = json.loads(done.stdout.strip().splitlines()[-1])
        return Birth(int(report["routines"]), str(report["first_turn"]))
    except (IndexError, KeyError, ValueError) as exc:
        raise BirthError("the new bot's first turn reported nothing readable") from exc


if __name__ == "__main__":
    sys.exit(main())
