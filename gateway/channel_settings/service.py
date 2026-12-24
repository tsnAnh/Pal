from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from gateway.channel_settings.resolver import (
    channel_chain,
    effective_from,
    scope_chain,
    store_for,
)
from gateway.channel_settings.store import scope_from_dict, scope_to_dict, settings_to_dict
from gateway.channel_settings.types import (
    PLATFORMS,
    Builtin,
    ChannelSettings,
    Effective,
    Platform,
    Scope,
    Source,
)


@dataclass(frozen=True)
class LiveChannel:
    id: str
    name: str
    kind: str
    answers: bool = True


@dataclass(frozen=True)
class LiveSpace:
    platform: Platform
    space_id: str
    name: str
    channels: Sequence[LiveChannel]


def scope_from_wire(platform: object, space: object = None, channel: object = None) -> Scope:
    if platform not in PLATFORMS:
        raise ValueError(f"platform must be one of: {', '.join(PLATFORMS)}")
    if channel and not space:
        raise ValueError("a channel needs its space")
    level = "channel" if channel else "space" if space else "defaults"
    return scope_from_dict({"level": level, "platform": platform, "space_id": space, "channel_id": channel})


def read(home: str | Path | None, scope: Scope) -> dict[str, Any]:
    snapshot = store_for(home).snapshot()
    return _body(scope, snapshot.records.get(scope), snapshot.revision,
                 effective_from(snapshot.records, scope_chain(scope)))


def write(
    home: str | Path | None, scope: Scope, changes: Mapping[str, object], expected_revision: int | None
) -> dict[str, Any]:
    store_for(home).update(scope, changes, expected_revision=expected_revision)
    return read(home, scope)


def remove(home: str | Path | None, scope: Scope, expected_revision: int | None) -> dict[str, Any]:
    store_for(home).delete(scope, expected_revision=expected_revision)
    return read(home, scope)


def spaces_body(home: str | Path | None, live: Sequence[LiveSpace]) -> dict[str, Any]:
    snapshot = store_for(home).snapshot()
    spaces = []
    for space in live:
        channels = []
        for channel in space.channels:
            effective = effective_from(
                snapshot.records, channel_chain(space.platform, space.space_id, channel.id, (channel.name,)))
            channels.append({
                "id": channel.id, "name": channel.name, "kind": channel.kind,
                "enabled": effective.values.enabled and channel.answers, "mode": effective.values.mode.value})
        spaces.append({"platform": space.platform, "space_id": space.space_id, "name": space.name,
                       "channels": channels})
    return {"spaces": spaces, "revision": snapshot.revision}


def _body(scope: Scope, own: ChannelSettings | None, revision: int, effective: Effective) -> dict[str, Any]:
    return {
        "scope": scope_to_dict(scope),
        "settings": settings_to_dict(own or ChannelSettings(), keep_none=True),
        "effective": {
            "values": settings_to_dict(effective.values),
            "sources": {name: _source(source) for name, source in effective.sources.items()}},
        "revision": revision,
    }


def _source(source: Source) -> dict[str, str]:
    return {"level": "builtin"} if isinstance(source, Builtin) else scope_to_dict(source)
