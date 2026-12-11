"""Per-channel bot settings for Slack and Discord.

``types`` holds the scopes, settings and effective-view shapes. ``store`` persists one profile's
``channel_settings.json`` (validated, revisioned, atomic, cross-process locked). ``resolver`` answers
what applies to one inbound message and caches one store per profile home. ``migration`` moves the
old ``discord:``/``slack:`` config keys and env values into the store once. ``service`` is the wire
layer shared by the HTTP routes and the RPC methods.
"""

from gateway.channel_settings.resolver import resolve, store_for
from gateway.channel_settings.service import (
    LiveChannel,
    LiveSpace,
    read,
    remove,
    scope_from_wire,
    spaces_body,
    write,
)
from gateway.channel_settings.store import (
    ChannelSettingsStore,
    InvalidChange,
    StaleRevision,
    StoreCorrupt,
)
from gateway.channel_settings.types import (
    Audience,
    Builtin,
    Channel,
    ChannelSettings,
    Defaults,
    Effective,
    Mode,
    Scope,
    Space,
)

__all__ = [
    "Audience", "Builtin", "Channel", "ChannelSettings", "ChannelSettingsStore", "Defaults",
    "Effective", "InvalidChange", "LiveChannel", "LiveSpace", "Mode", "Scope", "Space",
    "StaleRevision", "StoreCorrupt", "read", "remove", "resolve", "scope_from_wire",
    "spaces_body", "store_for", "write",
]
