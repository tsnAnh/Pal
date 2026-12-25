"""A held APNs route (Apple rejected the push setup) shows in ``hermes status`` and ``hermes diag push``, read through
the same reader as ``hermes doctor``, and its explanation reads in the configured language."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from agent.i18n import t
from gateway import device_registry, push_apns, push_health
from hermes_cli.status import show_status
from tests.gateway.devices_harness import TOPIC, configure_apns, new_apns_stub, write_profile_config
from tests._fixtures.locale_overlay import write_overlay

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    write_profile_config(tmp_path)
    configure_apns(tmp_path, new_apns_stub())
    return tmp_path


def hold(root, reason="TopicDisallowed", environment="sandbox"):
    device_registry.record_push_config_error(
        root, environment=environment, topic=TOPIC, reason=reason,
        fingerprint=push_apns.load_config(root).fingerprint(), now=time.time())


def diag_push(root, *args):
    env = {**os.environ, "HERMES_HOME": str(root)}
    return subprocess.run([sys.executable, "-m", "hermes_cli.main", "diag", "push", *args], cwd=REPO, env=env,
                          capture_output=True, text=True, timeout=120, check=False)


def test_full_status_lists_the_held_route_with_reason_count_and_fix(home, capsys):
    hold(home)

    show_status(SimpleNamespace(full=True, deep=False))

    out = capsys.readouterr().out
    assert f"APNs key may not push to topic {TOPIC}" in out
    assert "TopicDisallowed" in out and "1x" in out and "push.apns.topic" in out


def test_summary_status_flags_the_held_route(home, capsys):
    hold(home, "BadEnvironmentKeyInToken", "production")

    show_status(SimpleNamespace(full=False, deep=False))

    assert "APNs key is Sandbox-only; Production devices can't receive push." in capsys.readouterr().out


def test_status_stays_quiet_without_a_held_route(home, capsys):
    show_status(SimpleNamespace(full=True, deep=False))

    assert "can't receive push" not in capsys.readouterr().out


def test_diag_push_json_reports_every_field_of_the_held_route(home):
    hold(home)

    result = diag_push(home, "--json")

    assert result.returncode == 0, result.stderr
    [route] = json.loads(result.stdout)
    assert (route["environment"], route["topic"], route["reason"], route["rejections"]) == (
        "sandbox", TOPIC, "TopicDisallowed", 1)
    assert route["since"] and "push.apns.topic" in route["fix"]


def test_diag_push_text_says_when_nothing_is_held(home):
    result = diag_push(home)

    assert result.returncode == 0, result.stderr
    assert "No held push route" in result.stdout


def test_the_explanation_follows_the_configured_language(monkeypatch):
    error = device_registry.PushConfigError("production", TOPIC, "BadEnvironmentKeyInToken", "f", 1.0, 1.0, 1)
    english = push_health.explain(error)

    write_overlay("de", {"gateway.push_health.problem_environment_key": "Nur {other}, nicht {environment}",
                         "gateway.push_health.fix_topic": "Thema"})
    monkeypatch.setenv("HERMES_LANGUAGE", "de")
    german = push_health.explain(error)

    assert german != english
    assert "Production" in german.problem and "Sandbox" in german.problem
    assert t("gateway.push_health.fix_topic") != t("gateway.push_health.fix_topic", lang="en")
