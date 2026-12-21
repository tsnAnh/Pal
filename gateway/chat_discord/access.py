from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from gateway.channel_settings.resolver import store_for
from gateway.channel_settings.types import Channel, Defaults, LEGACY_SPACE, Mode
from gateway.audience import AudiencePolicy, AudiencePolicyKind
from gateway.chat_audience import (
    AccessChange, AccessView, ApplyFailed, AudienceSettings, InvalidAccess, NotPending, bump_revision, read_revision,
)
from tui_gateway.chat_install import StaleRevision
from tui_gateway.contracts.chat_provider import AdapterState, AdapterStatus

from .default_profile import ALLOWED_USERS_ENV, GATE_ENV_KEYS, ROLES_ENV, ScopeFactory
from .listed_threads import APPLY_LOCK, ListedThreads, by_place, with_settings
from .pending import PendingAccess
from .shared_adapter import SharedAdapter
from .thread_scope import ThreadScopes

logger = logging.getLogger(__name__)

PLATFORM = "discord"
SNOWFLAKE = re.compile(r"\d{1,20}")
_YAML_KEYS = {ALLOWED_USERS_ENV: "allow_from", ROLES_ENV: "allowed_roles"}


@dataclass(frozen=True)
class Gate:
    users: tuple[str, ...]
    roles: tuple[str, ...]
    channels: tuple[str, ...]
    require_mention: bool

    def __post_init__(self):
        object.__setattr__(self, "channels", tuple(sorted(self.channels)))

    def env(self) -> dict[str, str]:
        return {ALLOWED_USERS_ENV: ",".join(self.users), ROLES_ENV: ",".join(self.roles)}


def _split(raw: object) -> tuple[str, ...]:
    if isinstance(raw, (list, tuple)):
        parts = [str(part) for part in raw]
    else:
        parts = str(raw or "").split(",")
    return tuple(dict.fromkeys(part.strip() for part in parts if part.strip()))


def checked_ids(ids: tuple[str, ...]) -> tuple[str, ...]:
    if not all(SNOWFLAKE.fullmatch(item) for item in ids):
        raise InvalidAccess
    return tuple(dict.fromkeys(ids))


class DiscordAccess:
    """Who may talk to the shared Discord bot: the adapter's own allowlists, read and written where it reads them.

    Users and roles live in the default profile's ``.env`` (the adapter's first source) and the audience
    revision beside them in its config.yaml. Channels and require-mention are the default profile's channel
    settings: the channels enabled one by one while Discord's default is off, and whether the default mode
    is mention. A change is written, applied by rebuilding the running adapter, and only counted (revision
    bump) once the adapter is back online; otherwise the previous values are put back. Listed threads live in
    the default profile's config.yaml under ``discord.threads``; the adapter reads them live, so a threads-only
    change is written and counted without touching ``.env`` or the running adapter.
    """

    def __init__(self, scope: ScopeFactory, pending: PendingAccess, adapter: SharedAdapter):
        self._scope, self.pending, self._adapter = scope, pending, adapter

    def _gate(self) -> Gate:
        from hermes_cli.config import get_env_value, read_raw_config_readonly
        discord = read_raw_config_readonly().get("discord")
        yaml = discord if isinstance(discord, dict) else {}

        def values(env_key: str) -> tuple[str, ...]:
            return _split(get_env_value(env_key) or yaml.get(_YAML_KEYS[env_key]))

        records = store_for().records()
        defaults = records.get(Defaults(PLATFORM))
        gated = defaults is not None and defaults.enabled is False
        channels = tuple(dict.fromkeys(
            scope.channel_id for scope, settings in records.items()
            if gated and isinstance(scope, Channel) and scope.platform == PLATFORM and settings.enabled))
        return Gate(values(ALLOWED_USERS_ENV), values(ROLES_ENV), channels,
                    defaults is None or defaults.mode is not Mode.FREE)

    @property
    def threads(self) -> ListedThreads:
        return ListedThreads(self._scope)

    def read(self, owner: str | None) -> AudienceSettings:
        with self._scope():
            gate, revision = self._gate(), read_revision(PLATFORM)
        threads = by_place(self.threads.read())
        others = [user for user in gate.users if user != owner]
        kind = AudiencePolicyKind.LISTED if others or gate.roles or gate.channels else AudiencePolicyKind.OWNER_ONLY
        base = AudiencePolicy.owner_only()
        policy = AudiencePolicy(kind, frozenset(gate.users), base.include_restricted, base.member_turns_per_hour)
        view = AccessView(owner, gate.roles, gate.channels, gate.require_mention, tuple(self.pending.entries()),
                          self._adapter.status(), threads)
        return AudienceSettings(policy, revision, view)

    def _next(self, owner: str, change: AccessChange) -> Gate:
        with self._scope():
            current = self._gate()
        if not change.reset and (change.user_ids, change.role_ids, change.channel_ids, change.require_mention) == (
                None, None, None, None):
            return current
        if change.reset:
            current = Gate((), (), (), current.require_mention)
        users = checked_ids(change.user_ids) if change.user_ids is not None else current.users
        return Gate(
            tuple(dict.fromkeys([owner, *users])),
            checked_ids(change.role_ids) if change.role_ids is not None else current.roles,
            checked_ids(change.channel_ids) if change.channel_ids is not None else current.channels,
            current.require_mention if change.require_mention is None else change.require_mention)

    def write(self, owner: str, change: AccessChange, expected_revision: int) -> AudienceSettings:
        wanted = self._next(owner, change)
        threads = self.threads
        with APPLY_LOCK:
            with self._scope():
                if read_revision(PLATFORM) != expected_revision:
                    raise StaleRevision(PLATFORM)
                held, previous, held_threads = self._raw_env(), self._gate(), threads.held()
            stored = ThreadScopes.parse(held_threads)
            wanted_threads = stored if change.threads is None else with_settings(stored, change.threads)
            if wanted != previous:
                self._apply(wanted, previous, held)
            try:
                with self._scope():
                    if wanted_threads != stored:
                        threads.save(held_threads, stored, wanted_threads)
                    bump_revision(PLATFORM, expected_revision)
            except Exception as exc:
                self._undo(threads, held_threads if wanted_threads != stored else None, held, previous,
                           reloaded=wanted != previous)
                if isinstance(exc, StaleRevision):
                    raise
                raise ApplyFailed from None
        return self.read(owner)

    def _undo(self, threads: ListedThreads, held_threads: object, held: dict[str, str | None], previous: Gate,
              reloaded: bool) -> None:
        if held_threads is not None:
            with self._scope():
                threads.restore(held_threads)
        if reloaded:
            self._put_back(held, previous, reloaded=True)

    def _apply(self, wanted: Gate, previous: Gate, held: dict[str, str | None]) -> None:
        reloaded = False
        before = previous.env()
        try:
            with self._scope():
                self._write_env({key: value for key, value in wanted.env().items() if value != before[key]})
                self._write_channels(wanted)
                if self._gate() != wanted:
                    raise ApplyFailed
            reloaded = True
            if self._adapter.connect(changed=True).state is not AdapterState.online:
                raise ApplyFailed
        except Exception as exc:  # health: allow BLE001 -- gateway and adapter errors carry provider text; any failure restores the previous allowlist and is reported as apply_failed, with only the exception type logged
            logger.warning("discord access change not applied (%s)", type(exc).__name__)
            self._put_back(held, previous, reloaded)
            raise ApplyFailed from None

    def _write_channels(self, wanted: Gate) -> None:
        store = store_for()
        records = store.records()
        current = self._gate()
        if wanted.require_mention != current.require_mention:
            store.update(Defaults(PLATFORM), {"mode": None if wanted.require_mention else Mode.FREE.value})
        if wanted.channels == current.channels:
            return
        for scope, settings in records.items():
            if isinstance(scope, Channel) and scope.platform == PLATFORM and settings.enabled and (
                scope.channel_id not in wanted.channels
            ):
                store.update(scope, {"enabled": None})
        for channel_id in wanted.channels:
            scopes = [scope for scope in records if isinstance(scope, Channel) and scope.platform == PLATFORM
                      and scope.channel_id == channel_id] or [Channel(PLATFORM, LEGACY_SPACE, channel_id)]
            for scope in scopes:
                store.update(scope, {"enabled": True})
        store.update(Defaults(PLATFORM), {"enabled": False if wanted.channels else None})

    def _raw_env(self) -> dict[str, str | None]:
        from hermes_cli.config import get_env_value
        return {key: get_env_value(key) for key in GATE_ENV_KEYS}

    @staticmethod
    def _write_env(values: dict[str, str]) -> None:
        from hermes_cli.config import remove_env_value, save_env_value
        for key, value in values.items():
            save_env_value(key, value) if value else remove_env_value(key)

    def _put_back(self, held: dict[str, str | None], previous: Gate, reloaded: bool) -> None:
        with self._scope():
            self._write_env({key: value or "" for key, value in held.items()})
            self._write_channels(previous)
        if reloaded:
            try:
                self._adapter.connect(changed=True)
            except Exception as exc:  # health: allow BLE001 -- the failed change is already reported; only the exception type is logged
                logger.warning("discord access: previous allowlist not re-applied (%s)", type(exc).__name__)

    def approve(self, owner: str, user_id: str, expected_revision: int) -> AudienceSettings:
        if not any(entry.user_id == user_id for entry in self.pending.entries()):
            raise NotPending
        with self._scope():
            users = self._gate().users
        self.write(owner, AccessChange(user_ids=(*users, user_id)), expected_revision)
        self.pending.remove(user_id, quiet=False)
        return self.read(owner)

    def dismiss(self, owner: str, user_id: str) -> AudienceSettings:
        if not self.pending.remove(user_id, quiet=True):
            raise NotPending
        return self.read(owner)
