from __future__ import annotations

import copy
import threading
from collections.abc import Callable, Mapping
from dataclasses import fields, replace
from typing import Any

from gateway.chat_audience import InvalidAccess, bump_revision, read_revision

from .default_profile import PLATFORM, ScopeFactory, default_profile_scope
from .thread_scope import InvalidThreadScope, ThreadOutputs, ThreadScope, ThreadScopes

APPLY_LOCK = threading.Lock()
_ABSENT = object()
_SETTING_KEYS = frozenset({"replies", "require_mention", "audience"})
_OUTPUT_KEYS = frozenset(item.name for item in fields(ThreadOutputs))
_RETIRED_KEYS = frozenset({"interim"})
Edit = Callable[[ThreadScopes], Mapping[str, ThreadScope] | None]


def _threads_of(config: Mapping[str, Any]) -> object:
    discord = config.get("discord")
    return discord.get("threads", _ABSENT) if isinstance(discord, Mapping) else _ABSENT


def by_place(scopes: ThreadScopes) -> tuple[ThreadScope, ...]:
    return tuple(sorted(scopes.by_thread.values(), key=lambda scope: (
        len(scope.guild_id), scope.guild_id, len(scope.parent_id), scope.parent_id, scope.name.casefold(),
        scope.thread_id)))


def with_settings(stored: ThreadScopes, wanted: tuple[ThreadScope, ...]) -> ThreadScopes:
    ids = [scope.thread_id for scope in wanted]
    if len(set(ids)) != len(ids) or any(thread_id not in stored.by_thread for thread_id in ids):
        raise InvalidAccess
    return ThreadScopes({scope.thread_id: replace(
        stored.by_thread[scope.thread_id], replies=scope.replies, require_mention=scope.require_mention,
        audience=scope.audience, outputs=scope.outputs) for scope in wanted})


def edited(scope: ThreadScope, changes: Mapping[str, object]) -> ThreadScope:
    unknown = set(changes) - _SETTING_KEYS - _OUTPUT_KEYS - _RETIRED_KEYS
    if unknown:
        raise InvalidThreadScope(min(unknown))
    raw = scope.to_config()
    raw.update({key: value for key, value in changes.items() if key in _SETTING_KEYS})
    raw["outputs"] = {**raw["outputs"], **{key: value for key, value in changes.items() if key in _OUTPUT_KEYS}}
    return ThreadScope.from_config(scope.thread_id, raw)


class ListedThreads:
    def __init__(self, scope: ScopeFactory = default_profile_scope):
        self._scope = scope

    def read(self) -> ThreadScopes:
        from hermes_cli.config import read_raw_config_readonly
        with self._scope():
            return ThreadScopes.parse(_threads_of(read_raw_config_readonly()))

    def add(self, thread_id: str, parent_id: str, guild_id: str, name: str, parent_name: str) -> bool:
        scope = ThreadScope.from_config(thread_id, {
            "parent_id": parent_id, "guild_id": guild_id, "name": name, "parent_name": parent_name})
        return self._commit(lambda current: None if current.thread(scope.thread_id) else {
            **current.by_thread, scope.thread_id: scope}) is not None

    def remove(self, thread_id: str) -> ThreadScopes | None:
        return self._commit(lambda current: None if current.thread(thread_id) is None else {
            key: scope for key, scope in current.by_thread.items() if key != thread_id})

    def update(self, thread_id: str, changes: Mapping[str, object]) -> ThreadScope | None:
        def edit(current: ThreadScopes) -> Mapping[str, ThreadScope] | None:
            scope = current.thread(thread_id)
            return None if scope is None else {**current.by_thread, scope.thread_id: edited(scope, changes)}
        after = self._commit(edit)
        return None if after is None else after.thread(thread_id)

    def held(self) -> object:
        from hermes_cli.config import read_raw_config_readonly
        return copy.deepcopy(_threads_of(read_raw_config_readonly()))

    def save(self, held: object, current: ThreadScopes, wanted: ThreadScopes) -> None:
        kept = {key: value for key, value in held.items() if str(key) not in current.by_thread} if isinstance(
            held, Mapping) else {}
        self._write({**kept, **wanted.to_config()})

    def restore(self, held: object) -> None:
        self._write(held)

    @staticmethod
    def _write(block: object) -> None:
        from hermes_cli.config import load_config, save_config
        config = load_config()
        discord = config.get("discord")
        if not isinstance(discord, dict):
            discord = config["discord"] = {}
        if block is _ABSENT:
            discord.pop("threads", None)
        else:
            discord["threads"] = block
        save_config(config)

    def _commit(self, edit: Edit) -> ThreadScopes | None:
        with APPLY_LOCK, self._scope():
            held = self.held()
            current = ThreadScopes.parse(held)
            wanted = edit(current)
            if wanted is None:
                return None
            after = ThreadScopes(dict(wanted))
            if after == current:
                return after
            revision = read_revision(PLATFORM)
            self.save(held, current, after)
            try:
                bump_revision(PLATFORM, revision)
            except Exception:
                self.restore(held)
                raise
            return after
