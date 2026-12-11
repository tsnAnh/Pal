from __future__ import annotations

from dataclasses import dataclass, fields, replace
from enum import Enum
from types import MappingProxyType
from typing import Literal, Mapping

Platform = Literal["slack", "discord"]
PLATFORMS: tuple[Platform, ...] = ("slack", "discord")
LEGACY_SPACE = "*"


class Mode(str, Enum):
    MENTION = "mention"
    FREE = "free"


class Audience(str, Enum):
    OWNER = "owner"
    MEMBERS = "members"
    GUESTS = "guests"


@dataclass(frozen=True)
class Defaults:
    platform: Platform


@dataclass(frozen=True)
class Space:
    platform: Platform
    space_id: str


@dataclass(frozen=True)
class Channel:
    platform: Platform
    space_id: str
    channel_id: str


Scope = Defaults | Space | Channel


@dataclass(frozen=True)
class Builtin:
    pass


Source = Scope | Builtin


@dataclass(frozen=True)
class ChannelSettings:
    enabled: bool | None = None
    instructions: str | None = None
    model: str | None = None
    skills: tuple[str, ...] | None = None
    mode: Mode | None = None
    audience: Audience | None = None

    def is_empty(self) -> bool:
        return all(getattr(self, f.name) is None for f in fields(self))

    def over(self, inherited: ChannelSettings) -> ChannelSettings:
        return replace(inherited, **{f.name: v for f in fields(self) if (v := getattr(self, f.name)) is not None})


FIELDS: tuple[str, ...] = tuple(f.name for f in fields(ChannelSettings))

BUILTIN_VALUES = ChannelSettings(
    enabled=True, instructions="", model="", skills=(), mode=Mode.MENTION, audience=Audience.OWNER)


@dataclass(frozen=True)
class Effective:
    values: ChannelSettings
    sources: Mapping[str, Source]

    def __post_init__(self):
        object.__setattr__(self, "sources", MappingProxyType(dict(self.sources)))
