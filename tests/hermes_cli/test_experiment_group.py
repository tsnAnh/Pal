"""``experiment_group``: this install joins none of upstream's tests.

* Every test answers its control group, whatever the metrics consent or the machine's age.
* ``experiments.<name>`` in config.yaml turns one feature on, for that profile only.
* Nothing is drawn, written or sent; the daily snapshot says ``none``.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from cron.routine_offer import routine_offer_enabled
from hermes_cli import experiments
from hermes_cli.observability import shared_metrics_contract as contract
from hermes_cli.observability import shared_metrics_experiments
from hermes_cli.observability.shared_metrics import SharedMetricsStore
from hermes_cli.observability.shared_metrics_consent import OFFER_VERSION
from hermes_cli.observability.shared_metrics_snapshot import collect_install_snapshot

SCHEMA_PATH = (
    Path(__file__).resolve().parents[2] / "hermes_cli" / "observability" / "schemas"
    / "hermes.shared_metrics.v4.schema.json"
)
RESOURCE = {"architecture": "x86_64", "hermes_version": "test", "install_method": "git", "os_family": "linux"}
TEST = "routine_offer"


@pytest.fixture
def home(tmp_path, monkeypatch):
    root = tmp_path / ".hermes"
    root.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(root))
    return root


def _configure(home, *, share=None, **chosen):
    document = {}
    if share is not None:
        document["telemetry"] = {"shared_metrics": {"enabled": share, "send": share, "offer_version": OFFER_VERSION}}
    if chosen:
        document["experiments"] = chosen
    (home / "config.yaml").write_text(json.dumps(document))


@pytest.mark.parametrize("share", [None, True, False])
def test_every_test_answers_its_control_group(home, share):
    _configure(home, share=share)
    assert {experiments.experiment_group(name) for name in shared_metrics_experiments.EXPERIMENTS} == {"off"}
    assert routine_offer_enabled() is False
    assert experiments.experiment_group("no_such_test") is None
    assert not (home / "experiments.json").exists()


@pytest.mark.parametrize(("written", "group"), [("on", "on"), (True, "on"), ("off", "off"), (False, "off"), ("maybe", "off")])
def test_the_user_turns_one_feature_on_by_hand(home, written, group):
    _configure(home, routine_offer=written)
    assert experiments.experiment_group(TEST) == group
    assert routine_offer_enabled() is (group == "on")


def test_a_chosen_feature_never_enters_the_snapshot(home):
    _configure(home, share=True, routine_offer="on")
    snapshot = collect_install_snapshot({})
    assert {snapshot[field] for field in contract.EXPERIMENT_SNAPSHOT_DIMENSIONS} == {"none"}


def test_only_closed_values_reach_the_package(home, tmp_path):
    jsonschema = pytest.importorskip("jsonschema")
    _configure(home, share=True)
    inside = collect_install_snapshot({})
    older = {k: v for k, v in inside.items() if not k.startswith("experiment_")}
    store = SharedMetricsStore(tmp_path / "metrics.sqlite3", tmp_path / "outbox")
    for row in (inside, older):
        store.record_counter(contract.INSTALL_SNAPSHOT_METRIC, row, RESOURCE)
    for event in sorted(contract.ROUTINE_OFFER_EVENTS):
        fields = shared_metrics_experiments.routine_offer_fields(event=event, surface="desktop")
        store.record_counter(contract.ROUTINE_OFFER_METRIC, fields, RESOURCE)
    [path] = store.create_and_export_package()
    package = json.loads(path.read_text())
    schema = json.loads(SCHEMA_PATH.read_text())
    jsonschema.Draft202012Validator(schema).validate(package)

    labels = [m["dimensions"].get("experiment_routine_offer", "absent") for m in package["metrics"]
              if m["name"] == contract.INSTALL_SNAPSHOT_METRIC]
    assert sorted(labels) == sorted(["absent", "none"])
    assert shared_metrics_experiments.routine_offer_fields(event="my secret task", surface="desktop") is None
    assert shared_metrics_experiments.routine_offer_fields(event="shown", surface="/home/me")["execution_surface"] == "other"
    dimensions = schema["$defs"]["install_snapshot_counter"]["properties"]["dimensions"]
    for field, values in contract.EXPERIMENT_SNAPSHOT_DIMENSIONS.items():
        assert set(dimensions["properties"][field]["enum"]) == values and field not in dimensions["required"]
