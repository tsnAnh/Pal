"""Slack slash-command payload decoding: the gateway text and the thread anchor of a slash."""

from __future__ import annotations

from typing import Any, Optional

from agent.i18n import t
from gateway.platforms.event import MessageEvent, MessageType
from gateway.platforms.helpers import resolve_chat_skill


ENTRY_SLASHES = frozenset({"hermes", "pal", ""})


def _subcommand_map() -> dict[str, str]:
    from hermes_cli.commands_platforms import slack_subcommand_map
    return {**slack_subcommand_map(), "compact": "/compress"}


def _skill_command_text(slash_name: str, raw_text: str) -> Optional[str]:
    if slash_name == "skill":
        return raw_text
    words = raw_text.split(maxsplit=1)
    if slash_name in ENTRY_SLASHES and words[:1] == ["skill"]:
        return "".join(words[1:])
    return None


def _split_skill_name(text: str) -> tuple[str, str]:
    words = text.split(maxsplit=1)
    return (words[0].lstrip("/!"), "".join(words[1:])) if words else ("", "")


def _slash_skill_request(command: dict) -> Optional[tuple[str, str]]:
    slash_name = (command.get("command") or "").lstrip("/").strip()
    raw_text = str(command.get("text") or "")
    text = _skill_command_text(slash_name, raw_text)
    if text is None:
        text = raw_text if slash_name in ENTRY_SLASHES else f"{slash_name} {raw_text}"
    name, args = _split_skill_name(text)
    return (name, args) if name and name.lower() not in _subcommand_map() else None


def slash_command_text(command: dict) -> str:
    """Gateway message text for a slash payload. Native slashes keep Slack's raw argument
    payload verbatim (internal/trailing spacing). ``/hermes`` (or a missing ``command``) maps
    ``<subcommand> [args]`` via the registry, else free-form text is a regular question."""
    slash_name = (command.get("command") or "").lstrip("/").strip()
    raw_text = str(command.get("text") or "")
    skill_text = _skill_command_text(slash_name, raw_text)
    if skill_text is not None:
        name, args = _split_skill_name(skill_text)
        if not name or name.lower() in _subcommand_map():
            return "/commands"
        return f"/{name} {args}".strip()
    if slash_name not in ENTRY_SLASHES:
        return f"/{slash_name}" if not raw_text else f"/{slash_name} {raw_text}"
    legacy_text = raw_text.strip()
    subcommand_map = _subcommand_map()
    first_word = legacy_text.split()[0] if legacy_text.split() else ""
    if first_word in subcommand_map:
        rest = legacy_text[len(first_word) :].strip()
        mapped = subcommand_map[first_word]
        return f"{mapped} {rest}".strip() if rest else mapped
    return legacy_text or "/help"


def slash_thread_id(command: dict) -> Optional[str]:
    """Thread anchor for a slash payload so session-scoped commands (``/model``)
    hit the same thread session. Shape varies by surface: top-level or nested
    ``message``/``container``; ``thread_ts`` preferred over ``message_ts``."""
    nested = (command.get(k) for k in ("message", "container"))
    candidates = [command] + [n for n in nested if isinstance(n, dict)]
    for ts_key in ("thread_ts", "message_ts"):
        for payload in candidates:
            value = payload.get(ts_key)
            if value:
                return str(value)
    return None


async def skill_bang_command(adapter: Any, text: str, event: dict, channel_id: str, team_id: str) -> str:
    if not text.startswith("!") or not text[1:2].strip():
        return text
    token = text[1:].split(maxsplit=1)[0]
    name = token.split("@", 1)[0].lower()
    channel_type = event.get("channel_type") or ("im" if channel_id.startswith("D") else "")
    source = adapter._thread_session_source(
        channel_id, event.get("thread_ts"), event.get("user", ""), team_id,
        "dm" if channel_type in {"im", "mpim"} else "group")
    if await resolve_chat_skill(adapter, name, source) is None:
        return text
    return f"/{name}{text[1 + len(token):]}"


async def publish_slash_skill(adapter: Any, command: dict, event: MessageEvent) -> bool:
    request = _slash_skill_request(command)
    if request is None:
        return False
    name, args = request
    skill = await resolve_chat_skill(adapter, name, event.source, args)
    if skill is None:
        return False
    event.text = f"{skill.key} {args}".strip()
    event.message_type = MessageType.COMMAND
    if skill.refused:
        return False
    response_url = command.get("response_url", "")
    if response_url and slash_thread_id(command) is None:
        hint = t("platform.slack.slash.skill_thread_hint", name=skill.key.lstrip("/"))
        await adapter._send_slash_ephemeral({"response_url": response_url, "posts": 0}, [hint])
    return True

