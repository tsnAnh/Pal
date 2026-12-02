import pytest

from hermes_cli.profiles import write_profile_meta
from hermes_cli.reply_mode import DEFAULT_REPLY_MODE, ReplyMode, parse_reply_mode, read_reply_mode, write_reply_mode


@pytest.mark.parametrize("raw,expected", [
    ("short", ReplyMode.SHORT), ("normal", ReplyMode.NORMAL), ("detailed", ReplyMode.DETAILED),
    (" Detailed ", ReplyMode.DETAILED), ("NORMAL", ReplyMode.NORMAL),
])
def test_known_modes_parse(raw, expected):
    assert parse_reply_mode(raw) is expected


@pytest.mark.parametrize("raw", [None, "", "verbose", "long", 3, True, ["detailed"], {"mode": "detailed"}])
def test_unknown_or_unreadable_values_are_short(raw):
    assert DEFAULT_REPLY_MODE is ReplyMode.SHORT
    assert parse_reply_mode(raw) is ReplyMode.SHORT


def test_a_bot_with_no_profile_file_is_short(tmp_path):
    assert read_reply_mode(tmp_path) is ReplyMode.SHORT


@pytest.mark.parametrize("content", ["reply_mode: verbose\n", "reply_mode: [detailed]\n", "- not\n- a mapping\n", ": : :\n\t\x00bad"])
def test_a_saved_value_that_cannot_be_read_is_short(tmp_path, content):
    (tmp_path / "profile.yaml").write_text(content, encoding="utf-8")
    assert read_reply_mode(tmp_path) is ReplyMode.SHORT


@pytest.mark.parametrize("mode", list(ReplyMode))
def test_a_saved_mode_reads_back_and_keeps_the_rest_of_the_profile(tmp_path, mode):
    write_profile_meta(tmp_path, description="Keeps the books", display_name="Ledger")
    write_reply_mode(tmp_path, mode)
    assert read_reply_mode(tmp_path) is mode
    text = (tmp_path / "profile.yaml").read_text(encoding="utf-8")
    assert "Keeps the books" in text and "Ledger" in text


def test_changing_the_mode_is_seen_on_the_next_read(tmp_path):
    write_reply_mode(tmp_path, ReplyMode.DETAILED)
    assert read_reply_mode(tmp_path) is ReplyMode.DETAILED
    write_reply_mode(tmp_path, ReplyMode.NORMAL)
    assert read_reply_mode(tmp_path) is ReplyMode.NORMAL


def test_writing_an_unknown_mode_changes_nothing(tmp_path):
    write_reply_mode(tmp_path, ReplyMode.NORMAL)
    with pytest.raises(ValueError):
        write_reply_mode(tmp_path, "verbose")
    assert read_reply_mode(tmp_path) is ReplyMode.NORMAL
