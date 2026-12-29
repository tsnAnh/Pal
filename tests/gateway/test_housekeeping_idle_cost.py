"""What the gateway does per housekeeping pass must not grow with profiles that have nothing to do."""

import os
from types import SimpleNamespace

import hermes_yaml
from gateway import config_loader
from hermes_cli import config_effective
from tui_gateway import server


def test_reading_the_yaml_layers_again_parses_nothing_and_never_leaks_a_callers_edit(tmp_path, monkeypatch):
    (tmp_path / "config.yaml").write_text("gateway:\n  profile_routes:\n  - {platform: slack, profile: a}\n")
    first = config_loader.read_yaml_layers(tmp_path)
    first["gateway"]["profile_routes"].append("edited by a caller")
    old = (tmp_path / "config.yaml").stat().st_mtime - 60
    os.utime(tmp_path / "config.yaml", (old, old))
    config_loader.read_yaml_layers(tmp_path)
    parses = []
    real = hermes_yaml._load
    monkeypatch.setattr(hermes_yaml, "_load", lambda *a, **k: parses.append(1) or real(*a, **k))
    again = config_loader.read_yaml_layers(tmp_path)
    assert again["gateway"]["profile_routes"] == [{"platform": "slack", "profile": "a"}]
    assert parses == []


def test_only_a_profile_with_a_queue_is_drained(tmp_path, monkeypatch):
    from cron import scheduler, scheduler_preflight
    from gateway import run
    busy, idle = tmp_path / "busy", tmp_path / "idle"
    (busy / "cron").mkdir(parents=True)
    idle.mkdir()
    (busy / "cron" / "deliveries.db").touch()
    monkeypatch.setattr(run, "_handoff_watch_scopes", lambda _runner: [("busy", busy), ("idle", idle)])
    built, drained = [], []
    monkeypatch.setattr(scheduler_preflight, "shared_route_adapters_for_current_home",
                        lambda _adapters, **_kw: built.append(str(run.get_hermes_home())))
    monkeypatch.setattr(scheduler, "drain_delivery_queue",
                        lambda _adapters, _loop: drained.append(str(run.get_hermes_home())))
    runner = SimpleNamespace(_profile_adapters={"busy": {}, "idle": {}}, _profile_bot_platforms={})
    run._drain_restart_safe_cron_deliveries({"slack": object()}, None, runner)
    assert built == drained == [str(busy)]


def test_a_burst_reads_the_session_rows_once_per_broadcast_window(monkeypatch):
    reads, sent = [], []
    monkeypatch.setattr(server, "_CHANGE_WATCHES", {"sessions.changed": (0.5, lambda: reads.append(1) or len(reads), dict)})
    for name in ("_change_sigs", "_change_checked_at", "_change_broadcast_at"):
        monkeypatch.setattr(server, name, {})
    monkeypatch.setattr(server, "_broadcast_global_event", lambda event, _payload: sent.append(event))
    retries = [server._broadcast_watched_changes(now=100 + step / 2, interval_cap=0.5) for step in range(9)]
    assert len(reads) == 3 and len(sent) == 2
    assert retries[2] == {"sessions.changed": 102.5}
    server._broadcast_watched_changes(now=104.5, interval_cap=0.5)
    assert len(sent) == 3


def test_a_shared_effective_config_still_gives_other_callers_their_own_copy(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("display:\n  skin: mono\n")
    config_effective.load_user_config_effective(path)
    assert config_effective.load_user_config_effective(path, want_deepcopy=False)["display"]["skin"] == "mono"
    config_effective.load_user_config_effective(path)["display"]["skin"] = "edited"
    assert config_effective.load_user_config_effective(path, want_deepcopy=False)["display"]["skin"] == "mono"
