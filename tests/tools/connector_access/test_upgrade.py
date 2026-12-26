from __future__ import annotations

import json

import pytest

from hermes_cli.profiles import create_profile, delete_profile, rename_profile
from tests.tools.connector_access.world import GITHUB, LINEAR, install
from tools.connector_access import grants, record, server_refusal, upgrade
from tools.connector_access.record import BotAccess


@pytest.fixture
def old(tmp_path, monkeypatch):
    made = install(tmp_path, monkeypatch)
    made.servers(made.root, {"github": GITHUB, "linear": LINEAR, "notion": {**LINEAR, "url": "https://mcp.notion.com/mcp"},
                             "sentry": {**LINEAR, "url": "https://mcp.sentry.dev/mcp", "enabled": False},
                             "house-tools": {"url": "https://house.example/mcp"}})
    made.servers(made.other, {"vercel": {"url": "https://mcp.vercel.com"}, "private": {"url": "https://mine.example/mcp"}})
    made.sign_in("linear", made.root)
    made.sign_in("vercel", made.other)
    return made


KEPT = {"github", "linear", "house-tools"}


def usable(made, home) -> set[str]:
    with made.acting_as(home):
        return {slug for slug in (*KEPT, "notion", "sentry", "vercel") if server_refusal(slug, "read") is None}


def test_every_existing_bot_keeps_what_was_connected_and_nothing_more(old):
    assert usable(old, old.root) == KEPT
    assert usable(old, old.bot) == KEPT
    assert usable(old, old.other) == KEPT | {"vercel"}


def test_a_later_connector_and_a_new_bot_start_without_permission(old):
    upgrade.ensure()
    old.servers(old.root, {"github": GITHUB, "stripe": {"url": "https://mcp.stripe.com"}})
    fresh = create_profile("fresh", no_alias=True, no_skills=True)

    with old.acting_as(old.bot):
        assert server_refusal("stripe", "read") is not None and server_refusal("github", "read") is None
    with old.acting_as(fresh):
        assert server_refusal("github", "read") is not None


def test_a_copy_of_a_bot_starts_without_permission(old):
    copy = create_profile("copy", clone_from="writer", clone_all=True, no_alias=True)
    with old.acting_as(copy):
        assert server_refusal("github", "read") is not None


def test_an_app_only_one_bot_has_reads_as_connected_for_that_bot(old):
    from tools.connector_access.catalog import find

    with old.acting_as(old.other):
        assert find("vercel").connected
    with old.acting_as(old.bot):
        assert not find("vercel").connected


def test_the_upgrade_runs_once(old):
    upgrade.ensure()
    grants.set_allowed("helper", "github", False)
    upgrade.ensure()
    assert "github" not in grants.bots()["helper"].allowed


def test_permission_follows_a_rename_and_ends_with_a_delete(old, monkeypatch):
    monkeypatch.setattr("hermes_cli.profiles._live_default_multiplexer", lambda: False)
    upgrade.ensure()
    rename_profile("helper", "aide")
    assert "github" in grants.bots()["aide"].allowed and "helper" not in grants.bots()
    delete_profile("aide", yes=True)
    assert "aide" not in grants.bots()


def test_an_unreadable_old_config_refuses_and_leaves_the_upgrade_to_be_done_again(old):
    config = old.root / "config.yaml"
    good = config.read_text()
    config.write_text("mcp_servers: [unclosed")
    with old.acting_as(old.bot):
        assert "could not be read" in server_refusal("github", "read")
        assert not record.marker_path().exists()
        config.write_text(good)
        assert server_refusal("github", "read") is None


def test_hosted_apps_connected_before_the_upgrade_stay_allowed_and_later_ones_are_asked_for(old, monkeypatch):
    from tools.connector_access import hosted_refusal

    monkeypatch.setattr(upgrade, "connected_hosted_apps", lambda: frozenset({"gmail"}))
    with old.acting_as(old.bot):
        assert hosted_refusal("gmail", "send") is None
        monkeypatch.setattr(upgrade, "connected_hosted_apps", lambda: frozenset({"gmail", "drive"}))
        assert hosted_refusal("drive", "read") is not None


def test_a_damaged_record_is_never_repaired_by_a_bot_and_the_owner_can_start_over(old):
    upgrade.ensure()
    record.record_path().write_text("{")
    with old.acting_as(old.bot):
        assert server_refusal("github", "read") is not None
    grants.set_allowed("helper", "github", True)
    assert json.loads(record.record_path().read_text())["bots"] == {
        "helper": {"all_apps": False, "allowed": ["github"], "hosted_pending": False}}
    assert grants.bots()["helper"] == BotAccess(allowed=frozenset({"github"}))
