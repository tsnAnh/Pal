from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Optional

from gateway.channel_settings.resolver import resolve
from gateway.channel_settings.types import PLATFORMS
from gateway.config import ChannelOverride

if TYPE_CHECKING:
    from gateway.session import SessionSource


def with_channel_model(runner, source: Optional[SessionSource], override: Optional[ChannelOverride]) -> Optional[ChannelOverride]:
    """The channel's model from the per-channel settings store laid over a ``channel_overrides`` entry."""
    if source is None or not source.chat_id or source.platform.value not in PLATFORMS:
        return override
    aliases = tuple(str(key) for key in (source.thread_id, source.parent_chat_id) if key)
    model = resolve(
        source.platform.value, str(source.scope_id or ""), str(source.chat_id), aliases=aliases,
        home=runner._resolve_profile_home_for_source(source)).values.model
    return replace(override or ChannelOverride(), model=model) if model else override
