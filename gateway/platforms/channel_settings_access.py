"""Per-channel settings lookup bound to the profile that owns an adapter."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from gateway.channel_settings.resolver import resolve
from gateway.channel_settings.types import Effective
from hermes_cli.profiles import get_profile_dir


class ChannelSettingsAccessMixin:
    _owner_profile: Optional[str] = None

    def resolve_channel_settings(
        self, platform: str, space_id: Optional[str], channel_id: str, aliases: tuple[str, ...] = ()) -> Effective:
        return resolve(platform, space_id or "", channel_id, aliases=aliases, home=self.channel_settings_home())

    def channel_settings_home(self) -> Optional[Path]:
        owner = getattr(self, "_owner_profile", None)
        return get_profile_dir(owner) if owner else None
