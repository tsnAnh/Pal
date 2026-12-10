"""Per-channel bot settings for Slack and Discord: where the bot answers, how, and with what instructions.

Settings sit at three levels (``defaults`` per platform, ``space`` for one workspace or server, ``channel``).
A field left null inherits from the level above; ``effective`` shows each field's value and where it came from.
"""

from __future__ import annotations

from pydantic import Field

from .base import JsonValue, Result, WireEnum
from .common import ProfileParams
from .registry import method

MAX_SKILLS = 64


class ChannelPlatform(WireEnum):
    slack = "slack"
    discord = "discord"


class ChannelLevel(WireEnum):
    defaults = "defaults"
    space = "space"
    channel = "channel"


class ChannelSourceLevel(WireEnum):
    builtin = "builtin"
    defaults = "defaults"
    space = "space"
    channel = "channel"


class ChannelMode(WireEnum):
    mention = "mention"
    free = "free"


class ChannelAudience(WireEnum):
    owner = "owner"
    members = "members"
    guests = "guests"


class ChannelKind(WireEnum):
    text = "text"
    private = "private"
    dm = "dm"
    thread = "thread"


class ChannelFields(Result):
    enabled: bool | None = None
    instructions: str | None = None
    model: str | None = None
    skills: list[str] | None = None
    mode: ChannelMode | None = None
    audience: ChannelAudience | None = None


class ChannelScopeWire(Result):
    level: ChannelLevel
    platform: ChannelPlatform
    space_id: str | None = None
    channel_id: str | None = None


class ChannelSourceWire(Result):
    level: ChannelSourceLevel
    platform: ChannelPlatform | None = None
    space_id: str | None = None
    channel_id: str | None = None


class ChannelEffective(Result):
    values: ChannelFields
    sources: dict[str, ChannelSourceWire]


class ChannelScopeParams(ProfileParams):
    level: ChannelLevel
    platform: ChannelPlatform
    space_id: str | None = Field(default=None, max_length=128)
    channel_id: str | None = Field(default=None, max_length=128)


class ChannelsSetParams(ChannelScopeParams):
    """``changes`` lists only the fields to change; null puts a field back to inherit. A wrong value is
    ``invalid_input`` and nothing is written."""

    changes: dict[str, JsonValue]
    expected_revision: int | None = Field(default=None, ge=0)


class ChannelsDeleteParams(ChannelScopeParams):
    expected_revision: int | None = Field(default=None, ge=0)


class ChannelsResult(Result):
    scope: ChannelScopeWire
    settings: ChannelFields
    effective: ChannelEffective
    revision: int = Field(ge=0)


class LiveChannelWire(Result):
    id: str
    name: str
    kind: ChannelKind
    enabled: bool
    mode: ChannelMode


class LiveSpaceWire(Result):
    platform: ChannelPlatform
    space_id: str
    name: str
    channels: list[LiveChannelWire]


class ChannelsSpacesResult(Result):
    spaces: list[LiveSpaceWire]
    revision: int = Field(ge=0)


method("chat.channels.spaces", params=ProfileParams, result=ChannelsSpacesResult,
       doc="Every Slack workspace and Discord server the bot is installed in, with all its channels (also those not yet "
           "enabled) and whether the bot answers in each. unavailable when a chat app's channel list cannot load; keep the "
           "last list. Owner connections only.")
method("chat.channels.get", params=ChannelScopeParams, result=ChannelsResult,
       doc="One level's own settings and what applies there after inheriting. space_id for a space and a channel, "
           "channel_id for a channel. invalid_input for a scope that does not fit its level. Owner connections only.")
method("chat.channels.set", params=ChannelsSetParams, result=ChannelsResult,
       doc="Change fields of one level; takes effect on the next message, no restart. stale_revision when another device "
           "changed settings first; invalid_input writes nothing. Owner connections only.")
method("chat.channels.delete", params=ChannelsDeleteParams, result=ChannelsResult,
       doc="Put every field of one level back to inherit. stale_revision and invalid_input as in chat.channels.set. "
           "Owner connections only.")
