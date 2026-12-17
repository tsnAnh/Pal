import pytest

from hermes_cli.reply_mode import ReplyMode, write_reply_mode
from bots import roster_probe as bot_mode_probe
from tests.bots.test_bot_mode_probe import _make_bot_profile

SHORT_LINE = "one or two short sentences"
NORMAL_LINE = "short paragraph or a few bullets"
DETAILED_LINE = "Reply in full"


@pytest.fixture(autouse=True)
def _fresh_cache():
    bot_mode_probe._reset_cache_for_tests()
    yield
    bot_mode_probe._reset_cache_for_tests()


def _section(home, mode=None, raw=None):
    bot = _make_bot_profile(home, "scribe")
    if mode is not None:
        write_reply_mode(bot, mode)
    if raw is not None:
        with (bot / "profile.yaml").open("a", encoding="utf-8") as handle:
            handle.write(raw)
    return bot_mode_probe.get_bot_mode_protocol_section(bot, force_refresh=True)


def _only(section, line):
    return [name for name, text in (("short", SHORT_LINE), ("normal", NORMAL_LINE), ("detailed", DETAILED_LINE))
            if text in section] == [line]


def test_a_bot_with_no_mode_is_prompted_short(tmp_path):
    assert _only(_section(tmp_path / ".hermes"), "short")


@pytest.mark.parametrize("mode", list(ReplyMode))
def test_each_mode_gets_its_own_reply_length(tmp_path, mode):
    assert _only(_section(tmp_path / ".hermes", mode), mode.value)


@pytest.mark.parametrize("raw", ["reply_mode: verbose\n", "reply_mode: [detailed]\n", "reply_mode:\n"])
def test_an_unknown_saved_mode_is_prompted_short(tmp_path, raw):
    assert _only(_section(tmp_path / ".hermes", raw=raw), "short")


@pytest.mark.parametrize("mode", list(ReplyMode))
def test_every_mode_may_stay_silent_with_a_reaction(tmp_path, mode):
    section = _section(tmp_path / ".hermes", mode)
    assert "react_to_message" in section and "[SILENT]" in section
    assert "[SILENT] 👍" not in section
    assert "Never write filler" in section


def test_changing_the_mode_refreshes_a_stored_bot_chat_prompt(tmp_path):
    bot = _make_bot_profile(tmp_path / ".hermes", "scribe")
    before = bot_mode_probe.capability_fingerprint(bot)
    write_reply_mode(bot, ReplyMode.DETAILED)
    assert bot_mode_probe.capability_fingerprint(bot) != before
    write_reply_mode(bot, ReplyMode.SHORT)
    assert bot_mode_probe.capability_fingerprint(bot) == before
