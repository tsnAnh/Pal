from pathlib import Path

from ruamel.yaml import YAML

WORKFLOW = Path(__file__).resolve().parents[2] / ".github/workflows/release-mac.yml"


def _push() -> dict:
    return YAML(typ="base").load(WORKFLOW.read_text(encoding="utf-8"))["on"]["push"]


def test_push_to_main_builds_and_publishes_the_mac_app():
    assert _push()["branches"] == ["main"]


def test_main_builds_only_when_the_app_or_this_workflow_changed():
    assert set(_push()["paths"]) == {"apps/apple/**", ".github/workflows/release-mac.yml"}


def test_tag_releases_still_trigger():
    assert _push()["tags"] == ["mac-v*"]


def test_branch_builds_do_not_require_a_tag():
    steps = YAML(typ="base").load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["release"]["steps"]
    tag_only = {"Read the version from the tag", "Write release notes from the tag message"}
    for step in steps:
        if step.get("name") in tag_only:
            assert step["if"] == "github.ref_type == 'tag'"
