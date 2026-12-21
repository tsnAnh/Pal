from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field, fields
from enum import Enum
from typing import Any

from gateway.audience import DEFAULT_MEMBER_TURNS_PER_HOUR, AudiencePolicy, AudiencePolicyKind

logger = logging.getLogger(__name__)

_SNOWFLAKE = re.compile(r"\d{1,20}")
_TRUE_WORDS = frozenset({"true", "yes", "on", "1"})
_FALSE_WORDS = frozenset({"false", "no", "off", "0"})


class InvalidThreadScope(ValueError):
    pass


class ThreadAudience(str, Enum):
    OWNER = "owner"
    ALLOWED = "allowed"
    EVERYONE = "everyone"


@dataclass(frozen=True)
class ThreadOutputs:
    tool_progress: bool = False
    interim: bool = False
    status: bool = False
    warnings: bool = True

    @classmethod
    def from_config(cls, raw: object) -> ThreadOutputs:
        if raw is None:
            return cls()
        if not isinstance(raw, Mapping):
            raise InvalidThreadScope("outputs")
        defaults = cls()
        return cls(**{item.name: _flag(raw, item.name, getattr(defaults, item.name)) for item in fields(cls)})

    def display_overrides(self) -> dict[str, Any]:
        return {
            "tool_progress": "all" if self.tool_progress else "off",
            "interim_assistant_messages": self.interim,
            "long_running_notifications": self.status,
            "busy_ack_enabled": self.status,
            "busy_steer_ack_enabled": self.status,
            "busy_ack_detail": self.status,
            "suppress_warning_notifications": not self.warnings,
        }


@dataclass(frozen=True)
class ThreadScope:
    thread_id: str
    parent_id: str
    guild_id: str = ""
    name: str = ""
    parent_name: str = ""
    replies: bool = True
    require_mention: bool = True
    audience: ThreadAudience = ThreadAudience.ALLOWED
    outputs: ThreadOutputs = field(default_factory=ThreadOutputs)

    @property
    def owner_only(self) -> bool:
        return self.audience is ThreadAudience.OWNER

    @property
    def open_to_everyone(self) -> bool:
        return self.audience is ThreadAudience.EVERYONE

    @classmethod
    def from_config(cls, thread_id: object, raw: object) -> ThreadScope:
        if not isinstance(raw, Mapping):
            raise InvalidThreadScope("entry")
        guild_id = raw.get("guild_id")
        name, parent_name = raw.get("name", ""), raw.get("parent_name", "")
        if not isinstance(name, str) or not isinstance(parent_name, str):
            raise InvalidThreadScope("name")
        try:
            audience = ThreadAudience(raw.get("audience", ThreadAudience.ALLOWED.value))
        except ValueError:
            raise InvalidThreadScope("audience") from None
        return cls(
            thread_id=_snowflake(thread_id, "thread_id"),
            parent_id=_snowflake(raw.get("parent_id"), "parent_id"),
            guild_id="" if guild_id in (None, "") else _snowflake(guild_id, "guild_id"),
            name=name,
            parent_name=parent_name,
            replies=_flag(raw, "replies", True),
            require_mention=_flag(raw, "require_mention", True),
            audience=audience,
            outputs=ThreadOutputs.from_config(raw.get("outputs")),
        )

    def to_config(self) -> dict[str, Any]:
        return {
            "parent_id": self.parent_id,
            "guild_id": self.guild_id,
            "name": self.name,
            "parent_name": self.parent_name,
            "replies": self.replies,
            "require_mention": self.require_mention,
            "audience": self.audience.value,
            "outputs": asdict(self.outputs),
        }


@dataclass(frozen=True)
class ThreadPlace:
    scope: ThreadScope | None = None
    fenced: bool = False

    @property
    def active(self) -> bool:
        return self.scope is not None and not self.fenced


UNSCOPED = ThreadPlace()


@dataclass(frozen=True)
class ThreadScopes:
    by_thread: Mapping[str, ThreadScope] = field(default_factory=dict)
    fenced_parents: frozenset[str] = field(init=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "fenced_parents", frozenset(scope.parent_id for scope in self.by_thread.values()))

    @classmethod
    def parse(cls, raw: object) -> ThreadScopes:
        if not isinstance(raw, Mapping):
            if raw is not None:
                logger.debug("discord.threads is not a mapping; no thread is listed")
            return cls()
        parsed: dict[str, ThreadScope] = {}
        for thread_id, entry in raw.items():
            try:
                scope = ThreadScope.from_config(thread_id, entry)
            except InvalidThreadScope as exc:
                logger.debug("discord.threads entry skipped: invalid %s", exc)
                continue
            parsed[scope.thread_id] = scope
        return cls(parsed)

    def thread(self, thread_id: object) -> ThreadScope | None:
        return self.by_thread.get(str(thread_id)) if thread_id is not None else None

    def fences(self, channel_id: object) -> bool:
        return channel_id is not None and str(channel_id) in self.fenced_parents

    def active_thread_ids(self) -> frozenset[str]:
        return frozenset(thread_id for thread_id, scope in self.by_thread.items() if scope.replies)

    def place(self, channel_id: object, parent_id: object = None) -> ThreadPlace:
        scope = self.thread(channel_id)
        if scope is not None:
            return ThreadPlace(scope, fenced=not scope.replies)
        if self.fences(parent_id) or self.fences(channel_id):
            return ThreadPlace(fenced=True)
        return UNSCOPED

    def to_config(self) -> dict[str, dict[str, Any]]:
        return {thread_id: scope.to_config() for thread_id, scope in self.by_thread.items()}


def thread_audience_policy(config: Mapping[str, Any], chat_id: str | None, base: AudiencePolicy) -> AudiencePolicy:
    discord = config.get("discord")
    raw = discord.get("threads") if isinstance(discord, Mapping) else None
    place = ThreadScopes.parse(raw).place(chat_id)
    if not place.active:
        return base
    if place.scope.owner_only:
        return AudiencePolicy.owner_only()
    if place.scope.open_to_everyone:
        return AudiencePolicy(AudiencePolicyKind.WORKSPACE, base.members, True, DEFAULT_MEMBER_TURNS_PER_HOUR,
                              base.full_access)
    return base


def _snowflake(value: object, key: str) -> str:
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise InvalidThreadScope(key)
    text = str(value).strip()
    if not _SNOWFLAKE.fullmatch(text):
        raise InvalidThreadScope(key)
    return text


def _flag(raw: Mapping[str, Any], key: str, default: bool) -> bool:
    value = raw.get(key, default)
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().lower() in _TRUE_WORDS | _FALSE_WORDS:
        return value.strip().lower() in _TRUE_WORDS
    raise InvalidThreadScope(key)
