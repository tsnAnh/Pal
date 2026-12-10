"""Tests for Discord per-channel skills auto-skill resolution."""
from unittest.mock import MagicMock

from tests.gateway.channel_settings.helpers import configure


def _make_adapter():
    """Create a minimal DiscordAdapter with mocked config."""
    from plugins.platforms.discord.adapter import DiscordAdapter
    adapter = object.__new__(DiscordAdapter)
    adapter.config = MagicMock()
    adapter.config.extra = {}
    return adapter


class TestResolveChannelSkills:

    def test_match_by_parent_id(self):
        adapter = _make_adapter()
        configure("discord", "200", skills=["forum-skill"])
        assert adapter._resolve_channel_skills("999", parent_id="200") == ["forum-skill"]

    def test_thread_binding_wins_over_parent(self):
        adapter = _make_adapter()
        configure("discord", "700", skills=["parent-default"])
        configure("discord", "800", skills=["thread-specific"])
        assert adapter._resolve_channel_skills("800", parent_id="700") == ["thread-specific"]

    def test_a_server_specific_channel_setting_applies_only_in_that_server(self):
        adapter = _make_adapter()
        configure("discord", "100", space_id="1", skills=["server-one"])
        assert adapter._resolve_channel_skills("100", guild_id="1") == ["server-one"]
        assert adapter._resolve_channel_skills("100", guild_id="2") is None

    def test_no_match_returns_none(self):
        adapter = _make_adapter()
        configure("discord", "100", skills=["skill-a"])
        assert adapter._resolve_channel_skills("999") is None
