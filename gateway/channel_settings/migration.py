from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from agent.runtime_scope import bind_profile_scope
from agent.secret_scope import load_env_file
from gateway.channel_settings.store import (
    MIGRATION_DONE,
    MIGRATION_PENDING,
    ChannelSettingsStore,
)
from gateway.channel_settings.types import (
    LEGACY_SPACE,
    PLATFORMS,
    Channel,
    ChannelSettings,
    Defaults,
    Mode,
    Platform,
    Scope,
)
from hermes_cli.config import atomic_config_replace, read_user_config_raw, remove_env_value
from hermes_constants import get_hermes_home, hermes_home_key
from utils import atomic_json_write

BACKUP_FILENAME = "channel_settings.legacy-backup.json"

_CONFIG_KEYS: Mapping[Platform, tuple[str, ...]] = {
    "discord": ("require_mention", "free_response_channels", "allowed_channels",
                "channel_prompts", "channel_skill_bindings"),
    "slack": ("require_mention", "free_response_channels", "allowed_channels",
              "channel_prompts", "channel_skill_bindings", "require_mention_channels"),
}
_ENV_KEYS: Mapping[Platform, Mapping[str, str]] = {
    platform: {key: f"{platform.upper()}_{key.upper()}" for key in keys if not key.startswith("channel_")}
    for platform, keys in _CONFIG_KEYS.items()
}
_FALSE_WORDS = {"false", "0", "no", "off"}


def migrate_legacy(home: str | Path, store: ChannelSettingsStore) -> None:
    home = Path(home)
    state = store.migration
    if state == MIGRATION_DONE:
        return
    if state == MIGRATION_PENDING:
        _delete_legacy_keys(home)
        store.commit_migration({}, MIGRATION_DONE)
        return
    legacy = _read_legacy(home)
    if not any(legacy.values()):
        store.commit_migration({}, MIGRATION_DONE)
        return
    atomic_json_write(home / BACKUP_FILENAME, legacy, mode=0o600)
    store.commit_migration(_map_legacy(legacy), MIGRATION_PENDING)
    _delete_legacy_keys(home)
    store.commit_migration({}, MIGRATION_DONE)


def _read_legacy(home: Path) -> dict[str, dict[str, Any]]:
    config = read_user_config_raw(home / "config.yaml")
    env = load_env_file(home / ".env")
    legacy: dict[str, dict[str, Any]] = {}
    for platform in PLATFORMS:
        section = config.get(platform)
        section = section if isinstance(section, dict) else {}
        values: dict[str, Any] = {}
        for key in _CONFIG_KEYS[platform]:
            if section.get(key) is not None:
                values[key] = section[key]
            elif (env_value := env.get(_ENV_KEYS[platform].get(key, ""))) is not None:
                values[key] = env_value
        legacy[platform] = values
    return legacy


def _delete_legacy_keys(home: Path) -> None:
    config_path = home / "config.yaml"
    config = read_user_config_raw(config_path)
    changed = False
    for platform in PLATFORMS:
        section = config.get(platform)
        if not isinstance(section, dict):
            continue
        for key in _CONFIG_KEYS[platform]:
            if key in section:
                del section[key]
                changed = True
        if not section:
            del config[platform]
    if changed:
        atomic_config_replace(config_path, config)
    env = load_env_file(home / ".env")
    names = [name for platform in PLATFORMS for name in _ENV_KEYS[platform].values() if name in env]
    if names:
        with _profile(home):
            for name in names:
                remove_env_value(name)


@contextmanager
def _profile(home: Path) -> Iterator[None]:
    if hermes_home_key(home) == hermes_home_key(get_hermes_home()):
        yield
        return
    with bind_profile_scope(home, hydrate_secrets=False):
        yield


def _decode_json_list(raw: object) -> object:
    if isinstance(raw, str) and raw.lstrip().startswith("["):
        try:
            loaded = json.loads(raw)
        except ValueError:
            return raw
        if isinstance(loaded, list):
            return loaded
    return raw


def _ids(raw: object) -> list[str]:
    raw = _decode_json_list(raw)
    if raw is None or isinstance(raw, bool):
        return []
    items = raw if isinstance(raw, (list, tuple, set)) else str(raw).split(",")
    return list(dict.fromkeys(
        text for item in items if not isinstance(item, bool) and (text := str(item).strip())))


def _requires_mention(raw: object) -> bool:
    if isinstance(raw, str):
        return raw.strip().lower() not in _FALSE_WORDS
    return bool(raw)


def _skills(entry: object) -> tuple[str, ...]:
    if not isinstance(entry, dict):
        return ()
    names = entry.get("skills") or entry.get("skill")
    names = [names] if isinstance(names, str) else names if isinstance(names, list) else []
    return tuple(dict.fromkeys(name.strip() for name in names if isinstance(name, str) and name.strip()))


def _legacy_channel(platform: Platform, channel_id: str) -> Channel:
    return Channel(platform, LEGACY_SPACE, channel_id)


def _map_legacy(legacy: Mapping[str, Mapping[str, Any]]) -> dict[Scope, ChannelSettings]:
    fields_by_scope: dict[Scope, dict[str, object]] = {}

    def put(scope: Scope, **values: object) -> None:
        fields_by_scope.setdefault(scope, {}).update(values)

    for platform in PLATFORMS:
        values = legacy.get(platform, {})
        defaults = Defaults(platform)

        if "require_mention" in values and not _requires_mention(values["require_mention"]):
            put(defaults, mode=Mode.FREE)
        free = _ids(values.get("free_response_channels"))
        if "*" in free:
            put(defaults, mode=Mode.FREE)
        for channel_id in free:
            if channel_id != "*":
                put(_legacy_channel(platform, channel_id), mode=Mode.FREE)
        for channel_id in _ids(values.get("require_mention_channels")):
            put(_legacy_channel(platform, channel_id), mode=Mode.MENTION)
        allowed = [channel_id for channel_id in _ids(values.get("allowed_channels")) if channel_id != "*"]
        if allowed:
            put(defaults, enabled=False)
            for channel_id in dict.fromkeys([*allowed, *(c for c in free if c != "*")]):
                put(_legacy_channel(platform, channel_id), enabled=True)
        prompts = values.get("channel_prompts")
        for channel_id, prompt in (prompts.items() if isinstance(prompts, dict) else ()):
            if str(channel_id).strip() and isinstance(prompt, str) and prompt.strip():
                put(_legacy_channel(platform, str(channel_id).strip()), instructions=prompt.strip())
        bindings = values.get("channel_skill_bindings")
        for entry in (bindings if isinstance(bindings, list) else ()):
            skills = _skills(entry)
            if skills and str(entry.get("id", "")).strip():
                put(_legacy_channel(platform, str(entry["id"]).strip()), skills=skills)

    return {scope: ChannelSettings(**fields) for scope, fields in fields_by_scope.items()}
