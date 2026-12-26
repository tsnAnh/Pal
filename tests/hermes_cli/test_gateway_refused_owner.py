"""A control channel that refuses this client is reported as ``authorization``."""
from hermes_cli import gateway_runtime as runtime


def test_discovery_reports_a_refused_control_channel_as_authorization(monkeypatch, tmp_path):
    from hermes_cli import gateway_runtime_discovery as discovery
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(discovery, "query_identify",
                        lambda *_a, **_k: (_ for _ in ()).throw(PermissionError("control socket refused")))
    result = runtime.discover_gateway_endpoint(home, timeout=1)
    assert (result.state, result.reason_code) == ("inaccessible", "authorization")
