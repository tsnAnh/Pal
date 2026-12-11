from __future__ import annotations

from types import SimpleNamespace

from gateway.channel_model_override import with_channel_model
from gateway.channel_settings.resolver import store_for
from gateway.channel_settings.types import Channel
from gateway.config import ChannelOverride, Platform
from gateway.session import SessionSource
from hermes_constants import get_hermes_home


def runner():
    return SimpleNamespace(_resolve_profile_home_for_source=lambda source: get_hermes_home())


def source(platform=Platform.DISCORD, chat_id="300", scope_id="77", **extra):
    return SessionSource(platform=platform, chat_id=chat_id, chat_type="group", user_id="u", scope_id=scope_id, **extra)


def test_a_channels_model_becomes_the_model_of_its_turns():
    store_for().update(Channel("discord", "77", "300"), {"model": "claude-haiku"})

    assert with_channel_model(runner(), source(), None).model == "claude-haiku"


def test_the_channel_model_keeps_the_provider_and_prompt_of_an_existing_override():
    store_for().update(Channel("discord", "77", "300"), {"model": "claude-haiku"})
    existing = ChannelOverride(model="other", provider="anthropic", system_prompt="Hi")

    merged = with_channel_model(runner(), source(), existing)

    assert (merged.model, merged.provider, merged.system_prompt) == ("claude-haiku", "anthropic", "Hi")
    assert existing.model == "other"


def test_a_thread_inherits_its_parent_channels_model():
    store_for().update(Channel("discord", "77", "300"), {"model": "claude-haiku"})

    assert with_channel_model(runner(), source(chat_id="900", thread_id="900", parent_chat_id="300"), None).model == "claude-haiku"


def test_no_channel_model_means_the_bots_own():
    store_for().update(Channel("discord", "77", "300"), {"mode": "free"})
    existing = ChannelOverride(model="other")

    assert with_channel_model(runner(), source(), existing) is existing
    assert with_channel_model(runner(), source(), None) is None


def test_other_platforms_are_left_alone():
    store_for().update(Channel("discord", "77", "300"), {"model": "claude-haiku"})

    assert with_channel_model(runner(), source(platform=Platform.TELEGRAM), None) is None
