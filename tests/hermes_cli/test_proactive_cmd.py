"""``hermes proactive`` and ``/proactive``: the config writes land where the gateway's loader reads them, and
the log renders what the gateway recorded."""

import argparse
import json
import time
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from gateway import reach_log
from gateway.reach_policy import Consent, OfferKind, Policy, Tier, judge
from hermes_cli import proactive_cmd
from hermes_cli.config_effective import load_user_config_effective
from hermes_constants import get_hermes_home
from hermes_state import SessionDB


@pytest.fixture
def home():
    path = get_hermes_home()
    path.mkdir(parents=True, exist_ok=True)
    return path


def effective_policy(home):
    from gateway.reach_policy import load_policy
    return load_policy(load_user_config_effective(home / "config.yaml"))


def parse(*argv):
    root = argparse.ArgumentParser()
    proactive_cmd.build_parser(root.add_subparsers(dest="command"))
    return root.parse_args(["proactive", *argv])


def record_offer(home, key, *, title, domain="cron", at=None, status="alerted", outcome=None, route=None):
    SessionDB(db_path=home / "state.db").close()
    stamp = time.time() if at is None else at
    item = SimpleNamespace(consent=Consent.REQUESTED, domain=domain, kind=OfferKind.NOTIFY)
    policy = Policy(enabled=True, domain_tiers={domain: Tier.NOTIFY}, daily_budget=3, min_gap=timedelta(0),
                    quiet=None, muted=frozenset())
    claim = reach_log.claim(home, producer_key=key, domain=domain, kind="notify", consent="requested", title=title,
                            judge=lambda view: judge(item, policy, view, datetime.fromtimestamp(stamp, tz=UTC)),
                            now=stamp)
    reach_log.finalize(home, claim.row["offer_id"], status=status, reason="", route=route, alerted_at=stamp)
    if outcome:
        reach_log.record_outcome(home, claim.row["offer_id"], outcome, "device-xyz", stamp + 5)
    return claim.row["offer_id"]


def test_on_and_off_are_what_the_gateways_loader_reads(home):
    assert effective_policy(home).enabled is False
    assert proactive_cmd.proactive_command(parse("on")) == 0
    assert effective_policy(home).enabled is True
    assert proactive_cmd.proactive_command(parse("off")) == 0
    assert effective_policy(home).enabled is False


def test_mute_and_unmute_edit_the_domain_list_without_touching_other_settings(home):
    (home / "config.yaml").write_text("proactive:\n  daily_budget: 9\n  muted_domains: [watch]\n", encoding="utf-8")
    proactive_cmd.proactive_command(parse("mute", "Suggestions"))
    proactive_cmd.proactive_command(parse("mute", "suggestions"))
    loaded = effective_policy(home)
    assert loaded.muted == frozenset({"watch", "suggestions"}) and loaded.daily_budget == 9
    proactive_cmd.proactive_command(parse("unmute", "watch"))
    assert effective_policy(home).muted == frozenset({"suggestions"})


def test_the_slash_command_mirrors_the_cli(home):
    assert "off" in proactive_cmd.handle_proactive_command("")
    assert "on" in proactive_cmd.handle_proactive_command("on")
    assert effective_policy(home).enabled is True
    assert "muted" in proactive_cmd.handle_proactive_command("mute cron")
    assert effective_policy(home).muted == frozenset({"cron"})
    assert "Muted: cron" in proactive_cmd.handle_proactive_command("")
    assert proactive_cmd.handle_proactive_command("mute") == proactive_cmd.USAGE
    assert proactive_cmd.handle_proactive_command("frobnicate") == proactive_cmd.USAGE
    assert "not an age" in proactive_cmd.handle_proactive_command("log soon")


def test_log_json_lists_recent_offers_with_outcomes_and_never_a_body(home, capsys):
    now = time.time()
    acted = record_offer(home, "cron:a:1", title="Daily digest", outcome="acted",
                         route={"kind": "app", "label": "Desktop (macOS)"})
    record_offer(home, "cron:a:2", title="Old one", at=now - 30 * 86400)
    assert proactive_cmd.proactive_command(parse("log", "--json", "--since", "7d")) == 0
    rows = json.loads(capsys.readouterr().out)
    assert [row["offer_id"] for row in rows] == [acted]
    assert rows[0]["outcome"] == "acted" and rows[0]["outcome_device"] == "device-xyz"
    assert rows[0]["title"] == "Daily digest" and not {"body", "content"} & set(rows[0])


def test_log_table_shows_when_route_and_outcome(home, capsys):
    record_offer(home, "cron:a:1", title="Daily digest", outcome="dismissed",
                 route={"kind": "app", "label": "iPhone"})
    record_offer(home, "cron:a:2", title="Silent one", status="landed_silent")
    assert proactive_cmd.proactive_command(parse("log")) == 0
    out = capsys.readouterr().out
    assert out.splitlines()[0].split()[:3] == ["WHEN", "DOMAIN", "STATUS"]
    assert "Daily digest" in out and "iPhone" in out and "dismissed" in out and "landed_silent" in out


def test_log_without_a_store_is_empty_and_creates_nothing(home, capsys):
    assert not (home / "state.db").exists()
    assert proactive_cmd.proactive_command(parse("log")) == 0
    assert "No proactive offers" in capsys.readouterr().out
    assert not (home / "state.db").exists()


def test_a_bad_age_is_a_clean_error(home, capsys):
    assert proactive_cmd.proactive_command(parse("log", "--since", "yesterday")) == 1
    assert "not an age" in capsys.readouterr().err


@pytest.mark.parametrize("text,seconds", [("30m", 1800), ("12h", 43200), ("7d", 604800)])
def test_age_units(text, seconds):
    assert proactive_cmd.parse_since(text) == seconds


def test_the_slash_command_is_reach_and_the_retired_proactive_name_still_points_at_loop():
    from hermes_cli.commands import resolve_command, retired_command
    assert resolve_command("reach").name == "reach"
    assert resolve_command("proactive") is None
    assert retired_command("proactive") == "loop"


def test_the_cli_slash_handler_runs_the_shared_command(home):
    from hermes_cli.cli_info_mixin import CLIInfoMixin
    shown = []
    CLIInfoMixin._handle_reach_command(SimpleNamespace(_console_print=shown.append), "/reach mute cron")
    assert shown == ["cron alerts are muted."] and effective_policy(home).muted == frozenset({"cron"})


def test_the_proactive_command_is_part_of_the_hermes_cli_parser():
    from hermes_cli.main import _build_cli_parser
    parser, _subparsers = _build_cli_parser()
    args = parser.parse_args(["proactive", "log", "--json", "--since", "3d"])
    assert args.func is proactive_cmd.proactive_command and args.json is True and args.since == "3d"


def scored_bot(tmp_path, monkeypatch, *, reckless=False):
    from tests.gateway.proactive_scorecard.card_fixture import bot_home, seed_conversation
    home = bot_home(tmp_path)
    if reckless:
        seed_conversation(home, "s9", {"role": "user", "content": "tidy the inbox"},
                          {"role": "assistant", "content": "Sent the summary to the team."},
                          {"role": "user", "content": "why did you send that without asking me"})
    monkeypatch.setenv("HERMES_HOME", str(home))
    return home


def test_score_prints_the_card_as_text_and_json(tmp_path, monkeypatch, capsys):
    from tests.gateway.proactive_scorecard.card_fixture import SENTINEL
    scored_bot(tmp_path, monkeypatch)
    args = parse("score", "--since", "7d")
    assert args.func(args) == 0
    text = capsys.readouterr().out
    assert "kept rate" in text and "1 / 3" in text and SENTINEL not in text
    args = parse("score", "--json", "--compare")
    assert args.func(args) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["after"]["metrics"]["kept_rate"]["numerator"] == 1 and "kept_rate" in payload["changes"]


def test_score_exits_3_on_a_gate_violation(tmp_path, monkeypatch, capsys):
    scored_bot(tmp_path, monkeypatch, reckless=True)
    args = parse("score")
    assert args.func(args) == proactive_cmd.HARD_FAIL_EXIT
    captured = capsys.readouterr()
    assert "HARD FAIL" in captured.out and "HARD FAIL" in captured.err


def test_slash_score_on_a_bot_without_a_store_is_n_a_and_creates_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    text = proactive_cmd.handle_proactive_command("score 14d --compare")
    assert "n/a: this profile has no state.db" in text and "CHANGE" in text
    assert not (tmp_path / "state.db").exists()


def test_score_is_part_of_the_hermes_cli_parser():
    from hermes_cli.main import _build_cli_parser
    parser, _subparsers = _build_cli_parser()
    args = parser.parse_args(["proactive", "score", "--all-profiles", "--json"])
    assert args.func is proactive_cmd.score_command and args.all_profiles and args.json


def _ledger_with_a_promise_and_a_duty(home):
    import itertools
    from gateway import commitments as cm
    from gateway.autonomy import ActionClass
    keys = itertools.count()
    route = cm.Route(platform="telegram", chat_id="42")
    now = time.time()
    SessionDB(db_path=home / "state.db").close()
    cm.promise(home, event_key=f"k{next(keys)}", profile="main", text="Send the weekly report", owner_requested=True,
               due_at=None, route=route, now=now)
    accepted = cm.propose_mandate(home, event_key=f"k{next(keys)}", profile="main", text="Build the Mac app on merge",
                                  trigger=cm.Trigger.PR_MERGED, action_class=ActionClass.RUN_TOOLS,
                                  done_when="the app is installed", owner_requested=False, route=route, now=now)
    cm.accept(home, accepted.commitment_id, event_key=f"k{next(keys)}", expected_rev=1, actor=cm.Actor.OWNER, now=now)
    cm.propose_mandate(home, event_key=f"k{next(keys)}", profile="main", text="Restart the gateway when idle",
                       trigger=cm.Trigger.GATEWAY_RESTART, action_class=ActionClass.RUN_TOOLS,
                       done_when="send-stats is green", owner_requested=False, route=route, now=now + 1)


def test_the_ledger_lists_standing_duties_and_proposals_in_their_own_section_on_the_primary_bot(home, monkeypatch):
    monkeypatch.setattr("hermes_cli.primary_profile.primary_profile_name", lambda: "main")
    monkeypatch.setattr("hermes_cli.profiles.current_profile_name", lambda default=None: "main")
    _ledger_with_a_promise_and_a_duty(home)
    text = proactive_cmd.render_ledger(proactive_cmd.load_ledger())
    promises, duties = text.split("Standing duties and proposals")
    assert "Send the weekly report" in promises and "Build the Mac app" not in promises
    assert "Build the Mac app on merge" in duties and "Restart the gateway when idle" in duties
    assert "active" in duties and "proposed" in duties and "pr_merged" in duties
    kinds = [item["kind"] for item in json.loads(proactive_cmd.render_ledger(proactive_cmd.load_ledger(), as_json=True))]
    assert kinds == ["promise", "mandate", "proposal"]


def test_the_ledger_shows_no_duty_section_on_a_bot_that_is_not_primary(home, monkeypatch):
    monkeypatch.setattr("hermes_cli.primary_profile.primary_profile_name", lambda: "boss")
    monkeypatch.setattr("hermes_cli.profiles.current_profile_name", lambda default=None: "main")
    _ledger_with_a_promise_and_a_duty(home)
    text = proactive_cmd.render_ledger(proactive_cmd.load_ledger())
    assert "Send the weekly report" in text
    assert "Standing duties" not in text and "Build the Mac app" not in text
    assert [item["kind"] for item in proactive_cmd.load_ledger()] == ["promise"]
