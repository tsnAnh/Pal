"""``hermes doctor`` reports an APNs setup that Apple rejected, with the fix, until the setup changes or push works."""
import time

from gateway import device_registry, push_apns
from hermes_cli.doctor_push import _check_push_delivery
from tests.gateway.devices_harness import TOPIC, configure_apns, new_apns_stub, write_profile_config


def configured_root(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    write_profile_config(tmp_path)
    configure_apns(tmp_path, new_apns_stub())
    return tmp_path


def reject(root, reason, environment="production"):
    device_registry.record_push_config_error(
        root, environment=environment, topic=TOPIC, reason=reason,
        fingerprint=push_apns.load_config(root).fingerprint(), now=time.time())


def test_a_sandbox_only_key_is_reported_with_its_fix(tmp_path, monkeypatch, capsys):
    root = configured_root(tmp_path, monkeypatch)
    reject(root, "BadEnvironmentKeyInToken")

    finding = _check_push_delivery(False)

    out = capsys.readouterr().out
    assert "APNs key is Sandbox-only; Production devices can't receive push." in out
    assert "Sandbox & Production access" in out
    assert len(finding.manual_issues) == 1


def test_a_topic_the_key_may_not_push_to_names_the_topic(tmp_path, monkeypatch, capsys):
    root = configured_root(tmp_path, monkeypatch)
    reject(root, "TopicDisallowed", "sandbox")

    _check_push_delivery(False)

    assert f"APNs key may not push to topic {TOPIC}" in capsys.readouterr().out


def test_an_error_recorded_under_an_older_configuration_is_not_reported(tmp_path, monkeypatch, capsys):
    root = configured_root(tmp_path, monkeypatch)
    device_registry.record_push_config_error(
        root, environment="production", topic=TOPIC, reason="TopicDisallowed", fingerprint="older", now=time.time())

    finding = _check_push_delivery(False)

    assert "can't receive push" not in capsys.readouterr().out
    assert finding.manual_issues == []


def test_a_cleared_error_leaves_doctor_clean(tmp_path, monkeypatch, capsys):
    root = configured_root(tmp_path, monkeypatch)
    reject(root, "BadEnvironmentKeyInToken")
    device_registry.clear_push_config_error(root, environment="production", topic=TOPIC)

    finding = _check_push_delivery(False)

    assert "no rejected configuration" in capsys.readouterr().out
    assert finding.manual_issues == []


def test_doctor_does_not_create_the_device_database_when_push_is_not_configured(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))

    finding = _check_push_delivery(False)

    assert "not configured" in capsys.readouterr().out
    assert finding.manual_issues == [] and not (tmp_path / device_registry.DB_NAME).exists()
