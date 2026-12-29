import subprocess
import sys
from types import SimpleNamespace

import pytest

from gateway import control_socket
from hermes_cli import gateway as gw
from hermes_cli import gateway_lifecycle_guards, update_cmd_fleet, update_cmd_posix_pause, update_fleet_scope

pytestmark = pytest.mark.platforms("posix")

LABEL = "ai.hermes.gateway"


@pytest.fixture
def busy_gateway(monkeypatch, tmp_path):
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
    seen = SimpleNamespace(process=proc, pid=proc.pid, takes_force=True, exits=True, forced=0, polite=0, kickstarts=0)

    def _control(home, verb, params=None, **_):
        if verb == "identify":
            return {"pid": proc.pid}
        if verb == "pause-for-update" and (params or {}).get("force") and seen.takes_force:
            seen.forced += 1
            if seen.exits:
                proc.kill()
                proc.wait()
            return {"pid": proc.pid, "pausing": True, "force": True}
        return None

    def _polite(pid, drain_timeout, **_):
        seen.polite += 1
        return False

    def _run(cmd, **_):
        seen.kickstarts += cmd[:3] == ["launchctl", "kickstart", "-k"]
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(control_socket, "query_gateway_control", _control)
    monkeypatch.setattr("gateway.status.get_running_pid", lambda *a, **k: proc.pid)
    monkeypatch.setattr(gw, "_graceful_restart_via_sigusr1", _polite)
    monkeypatch.setattr(gw, "probe_gateway_loop_liveness", lambda *a, **k: "alive")
    monkeypatch.setattr(gw, "get_launchd_label", lambda: LABEL)
    monkeypatch.setattr(gw, "_launchd_domain", lambda: "gui/501")
    monkeypatch.setattr(gw, "get_launchd_plist_path", lambda: tmp_path / f"{LABEL}.plist")
    monkeypatch.setattr(gw, "refresh_launchd_plist_if_needed", lambda: True)
    monkeypatch.setattr(gw, "_wait_for_launchd_service_pid", lambda *a, **k: True)
    monkeypatch.setattr(gw, "_wait_for_api_server_port_free", lambda *a, **k: None)
    monkeypatch.setattr(gw.subprocess, "run", _run)
    monkeypatch.setattr(update_cmd_fleet, "_gateway_home_for_pid", lambda pid: tmp_path)
    monkeypatch.setattr(update_fleet_scope, "gateway_pid_foreign_checkout", lambda pid: None)
    yield seen
    update_cmd_posix_pause.adopt_left_pending(None)
    if proc.poll() is None:
        proc.kill()
        proc.wait()


@pytest.fixture
def restart(monkeypatch):
    monkeypatch.setattr(gw, "_refuse_from_inside_gateway", lambda *a: None)
    monkeypatch.setattr("hermes_cli.gateway_profile_lifecycle.profile_lifecycle", lambda *a: False)
    monkeypatch.setattr(gw, "_guard_named_profile_under_multiplexer", lambda **k: None)
    monkeypatch.setattr(gw, "_dispatch_via_service_manager_if_s6", lambda *a: False)
    monkeypatch.setattr(gw, "_reap_unsupervised_gateway_orphans", lambda: None)
    monkeypatch.setattr(gw, "_installed_service_kind", lambda: "launchd")
    monkeypatch.setattr(gateway_lifecycle_guards, "refusal_lines", lambda *a, **k: [
        "Refusing to restart the gateway: 1 live session(s) would be interrupted.", "  • chat", "", ""])
    return lambda **flags: gw._cmd_restart(SimpleNamespace(**flags))


def test_a_confirmed_interruption_restarts_now(busy_gateway, restart, monkeypatch):
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True, raising=False)
    monkeypatch.setattr("hermes_cli.cli_output.prompt_yes_no", lambda *a, **k: True)
    restart()
    assert (busy_gateway.forced, busy_gateway.polite, busy_gateway.kickstarts) == (1, 0, 0)


@pytest.mark.parametrize("takes_force, exits", [(True, True), (True, False), (False, False)],
                         ids=["stops", "outlives-its-stop", "takes-no-force"])
def test_the_yes_flag_restarts_only_once_the_old_gateway_is_gone(
        busy_gateway, restart, monkeypatch, takes_force, exits):
    monkeypatch.setattr("hermes_cli.update_cmd_force_stop.FORCE_KILL_AFTER_S", 1.0)
    busy_gateway.takes_force, busy_gateway.exits = takes_force, exits
    restart(interrupt=True)
    assert busy_gateway.process.poll() is not None
    assert (busy_gateway.forced, busy_gateway.polite, busy_gateway.kickstarts) == (int(takes_force), 0, 0)


def test_an_update_recovery_restart_still_lets_live_work_finish(busy_gateway, restart, monkeypatch):
    monkeypatch.setenv("HERMES_UPDATE_RESTART_RECOVERY", "1")
    restart(interrupt=True)
    assert (busy_gateway.forced, busy_gateway.polite, busy_gateway.kickstarts) == (0, 1, 0)


def test_force_stops_a_gateway_that_takes_no_force(busy_gateway):
    busy_gateway.takes_force = False
    update_cmd_posix_pause.adopt_left_pending({"force": True})
    assert update_cmd_fleet._drain_or_signal_gateway_for_update(busy_gateway.pid, 1800.0, "gateway")
    assert busy_gateway.process.wait(timeout=5) != 0
    assert busy_gateway.polite == 0


def _restart_own_launchd_job(pid):
    gw.get_launchd_plist_path().write_text("<plist/>", encoding="utf-8")
    update_cmd_fleet._restart_launchd_gateway_after_update(supervision_verify=False)


def _hand_over_one_gateway(pid):
    update_cmd_fleet._drain_or_signal_gateway_for_update(pid, 1800.0, "gateway")


@pytest.mark.parametrize("restart_gateway", [_restart_own_launchd_job, _hand_over_one_gateway])
@pytest.mark.parametrize("force", [True, False])
def test_the_updates_restart_waits_for_live_work_only_without_force(
        busy_gateway, monkeypatch, restart_gateway, force):
    monkeypatch.setattr("hermes_cli.update_fleet_scope.launchd_label_skip_notice", lambda label: None)
    update_cmd_posix_pause.adopt_left_pending({"force": force})
    restart_gateway(busy_gateway.pid)
    assert (busy_gateway.forced, busy_gateway.polite) == ((1, 0) if force else (0, 1))


def test_force_leaves_a_gateway_of_another_checkout_running(busy_gateway, monkeypatch):
    monkeypatch.setattr(update_fleet_scope, "gateway_pid_foreign_checkout", lambda pid: "/another/checkout")
    update_cmd_posix_pause.adopt_left_pending({"force": True})
    born = update_cmd_fleet._signalled_identity(busy_gateway.pid)
    assert not update_cmd_fleet._drain_or_signal_gateway_for_update(busy_gateway.pid, 1800.0, "gateway")
    assert update_cmd_fleet._restart_left_pending(busy_gateway.pid, "gateway", None, born)
    assert busy_gateway.forced == 0
