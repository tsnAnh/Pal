from __future__ import annotations

import json
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from types import MappingProxyType
from typing import Any

from gateway.channel_settings.types import (
    FIELDS,
    PLATFORMS,
    Audience,
    Channel,
    ChannelSettings,
    Defaults,
    Mode,
    Scope,
    Space,
)
from hermes_cli.auth import _file_lock
from utils import atomic_json_write, file_cache_version

STORE_FILENAME = "channel_settings.json"
FORMAT_VERSION = 1
LOCK_TIMEOUT_SECONDS = 15.0

MIGRATION_PENDING = "pending"
MIGRATION_DONE = "done"
_MIGRATION_STATES = (MIGRATION_PENDING, MIGRATION_DONE)


class InvalidChange(ValueError):
    pass


class StaleRevision(Exception):
    def __init__(self, expected: int, current: int):
        super().__init__(f"channel settings are at revision {current}, not {expected}")
        self.expected = expected
        self.current = current


class StoreCorrupt(Exception):
    def __init__(self, path: Path, reason: str):
        super().__init__(f"{path.name} is unreadable ({reason}); the file was left untouched")
        self.path = path


def scope_to_dict(scope: Scope) -> dict[str, str]:
    if isinstance(scope, Defaults):
        return {"level": "defaults", "platform": scope.platform}
    if isinstance(scope, Space):
        return {"level": "space", "platform": scope.platform, "space_id": scope.space_id}
    return {"level": "channel", "platform": scope.platform, "space_id": scope.space_id,
            "channel_id": scope.channel_id}


def scope_from_dict(raw: object) -> Scope:
    if not isinstance(raw, Mapping):
        raise ValueError("scope must be an object")
    level, platform = raw.get("level"), raw.get("platform")
    if platform not in PLATFORMS:
        raise ValueError(f"unknown platform {platform!r}")
    if level == "defaults":
        return Defaults(platform)
    space_id = _ident(raw.get("space_id"), "space_id")
    if level == "space":
        return Space(platform, space_id)
    if level == "channel":
        return Channel(platform, space_id, _ident(raw.get("channel_id"), "channel_id"))
    raise ValueError(f"unknown scope level {level!r}")


def _ident(value: object, label: str) -> str:
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise ValueError(f"{label} must be a non-empty string without surrounding spaces")
    return value


def settings_to_dict(settings: ChannelSettings, *, keep_none: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name in FIELDS:
        value = getattr(settings, name)
        if value is None:
            if keep_none:
                out[name] = None
            continue
        out[name] = value.value if isinstance(value, (Mode, Audience)) else list(value) if name == "skills" else value
    return out


def parse_field(name: str, value: object) -> object:
    if name == "enabled":
        if not isinstance(value, bool):
            raise InvalidChange("enabled must be true or false")
        return value
    if name == "instructions":
        if not isinstance(value, str):
            raise InvalidChange("instructions must be text")
        return value
    if name == "model":
        if not isinstance(value, str):
            raise InvalidChange("model must be text")
        return value.strip()
    if name == "skills":
        if not isinstance(value, (list, tuple)) or not all(isinstance(item, str) for item in value):
            raise InvalidChange("skills must be a list of names")
        return tuple(dict.fromkeys(item.strip() for item in value if item.strip()))
    if name in ("mode", "audience"):
        enum = Mode if name == "mode" else Audience
        try:
            return enum(value)
        except ValueError:
            raise InvalidChange(f"{name} must be one of: {', '.join(m.value for m in enum)}") from None
    raise InvalidChange(f"unknown setting {name!r}")


def parse_changes(changes: Mapping[str, object]) -> dict[str, object]:
    if not isinstance(changes, Mapping):
        raise InvalidChange("changes must be an object")
    return {name: None if value is None else parse_field(name, value) for name, value in changes.items()}


def _check_scope(scope: object) -> Scope:
    if not isinstance(scope, (Defaults, Space, Channel)):
        raise InvalidChange("unknown scope")
    try:
        scope_from_dict(scope_to_dict(scope))
    except ValueError as exc:
        raise InvalidChange(str(exc)) from None
    return scope


@dataclass(frozen=True)
class Snapshot:
    revision: int
    migration: str | None
    records: Mapping[Scope, ChannelSettings]


_EMPTY = Snapshot(0, None, MappingProxyType({}))


def _parse_document(path: Path, raw: bytes) -> Snapshot:
    try:
        doc = json.loads(raw.decode("utf-8-sig"))
        if not isinstance(doc, dict) or doc.get("version") != FORMAT_VERSION:
            raise ValueError("unsupported format")
        revision = doc["revision"]
        migration = doc.get("migration")
        if isinstance(revision, bool) or not isinstance(revision, int) or revision < 0:
            raise ValueError("bad revision")
        if migration is not None and migration not in _MIGRATION_STATES:
            raise ValueError("bad migration marker")
        records: dict[Scope, ChannelSettings] = {}
        for entry in doc["records"]:
            scope = scope_from_dict(entry["scope"])
            if scope in records:
                raise ValueError("duplicate scope")
            raw_settings = entry["settings"]
            if not isinstance(raw_settings, dict):
                raise ValueError("bad settings")
            settings = ChannelSettings(**parse_changes(raw_settings))
            if settings.is_empty():
                raise ValueError("empty record")
            records[scope] = settings
    except (ValueError, KeyError, TypeError, InvalidChange) as exc:
        raise StoreCorrupt(path, str(exc) or type(exc).__name__) from None
    return Snapshot(revision, migration, MappingProxyType(records))


def _document(snapshot: Snapshot) -> dict[str, Any]:
    doc: dict[str, Any] = {"version": FORMAT_VERSION, "revision": snapshot.revision}
    if snapshot.migration is not None:
        doc["migration"] = snapshot.migration
    doc["records"] = [
        {"scope": scope_to_dict(scope), "settings": settings_to_dict(settings)}
        for scope, settings in snapshot.records.items()]
    return doc


class ChannelSettingsStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._lock_path = self.path.with_name(self.path.name + ".lock")
        self._holder = threading.local()
        self._guard = threading.Lock()
        self._cached: tuple[tuple[Any, ...], Snapshot] | None = None

    def snapshot(self) -> Snapshot:
        try:
            version = file_cache_version(self.path)
        except FileNotFoundError:
            return _EMPTY
        with self._guard:
            if self._cached is not None and self._cached[0] == version:
                return self._cached[1]
        try:
            snapshot = _parse_document(self.path, self.path.read_bytes())
        except FileNotFoundError:
            return _EMPTY
        with self._guard:
            self._cached = (version, snapshot)
        return snapshot

    @property
    def revision(self) -> int:
        return self.snapshot().revision

    @property
    def migration(self) -> str | None:
        return self.snapshot().migration

    def get(self, scope: Scope) -> ChannelSettings:
        return self.snapshot().records.get(scope, ChannelSettings())

    def records(self) -> dict[Scope, ChannelSettings]:
        return dict(self.snapshot().records)

    def update(self, scope: Scope, changes: Mapping[str, object], *, expected_revision: int | None = None) -> int:
        _check_scope(scope)
        parsed = parse_changes(changes)

        def apply(snapshot: Snapshot) -> tuple[dict[Scope, ChannelSettings], str | None]:
            current = snapshot.records.get(scope, ChannelSettings())
            return _with_record(snapshot, scope, replace(current, **parsed)), snapshot.migration

        return self._mutate(apply, expected_revision)

    def delete(self, scope: Scope, *, expected_revision: int | None = None) -> int:
        _check_scope(scope)
        return self._mutate(
            lambda snapshot: (_with_record(snapshot, scope, ChannelSettings()), snapshot.migration),
            expected_revision)

    def commit_migration(self, records: Mapping[Scope, ChannelSettings], state: str) -> None:
        if state not in _MIGRATION_STATES:
            raise InvalidChange("unknown migration state")

        def apply(snapshot: Snapshot):
            if snapshot.migration == MIGRATION_DONE or (snapshot.migration == state and not records):
                return None
            merged = dict(snapshot.records)
            for scope, incoming in records.items():
                merged[scope] = merged.get(scope, ChannelSettings()).over(incoming)
            return merged, state

        self._mutate(apply, None)

    def _mutate(
        self,
        apply: Callable[[Snapshot], tuple[dict[Scope, ChannelSettings], str | None] | None],
        expected_revision: int | None,
    ) -> int:
        with _file_lock(self._lock_path, self._holder, LOCK_TIMEOUT_SECONDS,
                        f"Timed out waiting for the channel settings lock ({self.path})"):
            snapshot = self.snapshot()
            if expected_revision is not None and expected_revision != snapshot.revision:
                raise StaleRevision(expected_revision, snapshot.revision)
            outcome = apply(snapshot)
            if outcome is None:
                return snapshot.revision
            records, migration = outcome
            records_changed = records != dict(snapshot.records)
            if not records_changed and migration == snapshot.migration:
                return snapshot.revision
            updated = Snapshot(snapshot.revision + records_changed, migration, MappingProxyType(records))
            atomic_json_write(self.path, _document(updated))
            with self._guard:
                self._cached = None
            return updated.revision


def _with_record(snapshot: Snapshot, scope: Scope, settings: ChannelSettings) -> dict[Scope, ChannelSettings]:
    records = dict(snapshot.records)
    if settings.is_empty():
        records.pop(scope, None)
    else:
        records[scope] = settings
    return records

