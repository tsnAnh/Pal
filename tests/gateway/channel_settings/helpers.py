from __future__ import annotations

from gateway.channel_settings.resolver import store_for
from gateway.channel_settings.types import LEGACY_SPACE, Channel, Defaults, Platform


def configure(platform: Platform, channel_id: str | None = None, *, space_id: str = LEGACY_SPACE, **changes) -> None:
    scope = Defaults(platform) if channel_id is None else Channel(platform, space_id, channel_id)
    store_for().update(scope, changes)


def enable_only(platform: Platform, *channel_ids: str) -> None:
    configure(platform, enabled=False)
    for channel_id in channel_ids:
        configure(platform, channel_id, enabled=True)
