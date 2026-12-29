from __future__ import annotations

import json
from pathlib import Path

import pytest

from hermes_cli.observability import shared_metrics_contract as contract
from hermes_cli.observability.shared_metrics import SharedMetricsStore
from hermes_cli.observability.shared_metrics_snapshot import collect_install_snapshot

SCHEMA_PATH = (
    Path(__file__).resolve().parents[2] / "hermes_cli" / "observability" / "schemas"
    / "hermes.shared_metrics.v4.schema.json"
)
RESOURCE = {"architecture": "x86_64", "hermes_version": "test", "install_method": "git", "os_family": "linux"}


def test_rows_counted_before_a_feature_test_was_retired_still_package(tmp_path, monkeypatch):
    jsonschema = pytest.importorskip("jsonschema")
    home = tmp_path / ".hermes"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    current = collect_install_snapshot({})
    assert {current[field] for field in contract.EXPERIMENT_SNAPSHOT_DIMENSIONS} == {"none"}
    older = {k: v for k, v in current.items() if k not in contract.EXPERIMENT_SNAPSHOT_DIMENSIONS}

    store = SharedMetricsStore(tmp_path / "metrics.sqlite3", tmp_path / "outbox")
    for row in (current, older):
        store.record_counter(contract.INSTALL_SNAPSHOT_METRIC, row, RESOURCE)
    for event in sorted(contract.ROUTINE_OFFER_EVENTS):
        store.record_counter(contract.ROUTINE_OFFER_METRIC, {"event": event, "execution_surface": "desktop"}, RESOURCE)
    [path] = store.create_and_export_package()
    package = json.loads(path.read_text())
    jsonschema.Draft202012Validator(json.loads(SCHEMA_PATH.read_text())).validate(package)

    labels = [m["dimensions"].get("experiment_routine_offer", "absent") for m in package["metrics"]
              if m["name"] == contract.INSTALL_SNAPSHOT_METRIC]
    assert sorted(labels) == ["absent", "none"]
