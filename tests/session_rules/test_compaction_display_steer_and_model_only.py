import pytest

from agent.prompt_builder import steer_user_row
from session_rules.turns import (
    COMPRESSED_SUMMARY_METADATA_KEY,
    STEER_DISPLAY_KIND,
    STEER_MARKER_PREFIX,
    SUMMARY_PREFIX,
    _SUMMARY_END_MARKER,
    project_compaction_message_for_display,
)


def test_a_steer_merged_into_a_summary_row_shows_only_the_persons_words():
    steer = steer_user_row("use the blue one")
    row = {
        "role": "user", "display_kind": STEER_DISPLAY_KIND, COMPRESSED_SUMMARY_METADATA_KEY: True,
        "content": f"{SUMMARY_PREFIX}\nearlier work\n\n{_SUMMARY_END_MARKER}\n\n{steer['content']}",
    }
    stored = row["content"]
    shown = project_compaction_message_for_display(row)
    assert shown is not None
    assert shown["content"].strip() == "use the blue one"
    assert "display_kind" not in shown
    assert row["content"] == stored and STEER_MARKER_PREFIX in stored


@pytest.mark.parametrize(("row", "visible"), [
    ({"role": "user", "content": "Q1\n\nQ2", "display_metadata": {"model_only": True}}, False),
    ({"role": "user", "content": "Q1", "display_metadata": {"model_only": False}}, True),
    ({"role": "user", "content": "Q1", "display_metadata": {}}, True),
    ({"role": "user", "content": "Q1", "display_metadata": None}, True),
    ({"role": "user", "content": "Q1"}, True),
])
def test_only_a_user_row_flagged_model_only_projects_to_nothing(row, visible):
    shown = project_compaction_message_for_display(row)
    assert (shown is not None) is visible
    assert not visible or shown["content"] == "Q1"
