from __future__ import annotations

import threading
from collections.abc import Mapping, Sequence
from pathlib import Path

from gateway.channel_settings.migration import migrate_legacy
from gateway.channel_settings.store import STORE_FILENAME, ChannelSettingsStore
from gateway.channel_settings.types import (
    BUILTIN_VALUES,
    FIELDS,
    LEGACY_SPACE,
    Builtin,
    Channel,
    ChannelSettings,
    Defaults,
    Effective,
    Platform,
    Scope,
    Source,
    Space,
)
from hermes_constants import get_hermes_home, hermes_home_key

_STORES: dict[str, ChannelSettingsStore] = {}
_STORES_LOCK = threading.Lock()


def store_for(home: str | Path | None = None) -> ChannelSettingsStore:
    home_path = Path(home) if home is not None else get_hermes_home()
    key = hermes_home_key(home_path)
    with _STORES_LOCK:
        store = _STORES.get(key)
        if store is None:
            store = ChannelSettingsStore(home_path / STORE_FILENAME)
            migrate_legacy(home_path, store)
            _STORES[key] = store
        return store


def channel_chain(
    platform: Platform, space_id: str | None, channel_id: str, aliases: Sequence[str] = ()
) -> list[Scope]:
    names = [name for name in dict.fromkeys((channel_id, *aliases)) if name]
    spaces = [space for space in dict.fromkeys((space_id, LEGACY_SPACE)) if space]
    chain: list[Scope] = [Channel(platform, space, name) for space in spaces for name in names]
    if space_id:
        chain.append(Space(platform, space_id))
    chain.append(Defaults(platform))
    return chain


def scope_chain(scope: Scope) -> list[Scope]:
    if isinstance(scope, Channel):
        return channel_chain(scope.platform, scope.space_id, scope.channel_id)
    if isinstance(scope, Space):
        return [scope, Defaults(scope.platform)]
    return [scope]


def effective_from(records: Mapping[Scope, ChannelSettings], chain: Sequence[Scope]) -> Effective:
    values: dict[str, object] = {}
    sources: dict[str, Source] = {}
    for name in FIELDS:
        for scope in chain:
            found = getattr(records.get(scope), name, None)
            if found is not None:
                values[name], sources[name] = found, scope
                break
        else:
            values[name], sources[name] = getattr(BUILTIN_VALUES, name), Builtin()
    return Effective(ChannelSettings(**values), sources)


def resolve(
    platform: Platform,
    space_id: str | None,
    channel_id: str,
    *,
    aliases: Sequence[str] = (),
    home: str | Path | None = None,
) -> Effective:
    records = store_for(home).snapshot().records
    return effective_from(records, channel_chain(platform, space_id, channel_id, aliases))
