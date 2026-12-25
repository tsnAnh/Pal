"""Which loopback URL reaches the gateway api_server serving a profile (the peer forwarder's target)."""

import hermes_cli.config as _cfg_mod
import hermes_cli.web_server_cron as _web_server_cron


# ── gateway listener URL resolution (_gateway_api_target, the peer forwarder's target) ──


def _listener_url(profile, home):
    return _web_server_cron._gateway_api_target(profile, home)[0]


def test_listener_url_default_port(tmp_path, monkeypatch):
    monkeypatch.delenv("API_SERVER_PORT", raising=False)
    monkeypatch.delenv("GATEWAY_MULTIPLEX_PROFILES", raising=False)
    monkeypatch.setattr(_cfg_mod, "load_config", dict)
    assert _listener_url("default", tmp_path) == "http://127.0.0.1:8642"


def test_listener_url_config_yaml_port_wins(tmp_path, monkeypatch):
    """The profile config.yaml port (read via the CANONICAL load_config, per
    the config-read guard) wins over the process env API_SERVER_PORT."""
    monkeypatch.setenv("API_SERVER_PORT", "9999")
    monkeypatch.delenv("GATEWAY_MULTIPLEX_PROFILES", raising=False)
    monkeypatch.setattr(
        _cfg_mod,
        "load_config",
        lambda: {"platforms": {"api_server": {"extra": {"port": 8700}}}},
    )
    url = _listener_url("default", tmp_path)
    assert url == "http://127.0.0.1:8700"


def test_listener_url_profile_env_port(tmp_path, monkeypatch):
    """A non-default profile reads API_SERVER_PORT from its own .env, not the
    dashboard process env (per-profile-gateway topology)."""
    monkeypatch.setenv("API_SERVER_PORT", "9999")  # dashboard process env
    monkeypatch.delenv("GATEWAY_MULTIPLEX_PROFILES", raising=False)
    monkeypatch.setattr(_cfg_mod, "load_config", dict)
    monkeypatch.setattr(_web_server_cron, "_cron_default_profile", lambda: "default")
    (tmp_path / ".env").write_text("API_SERVER_PORT=8701\n", encoding="utf-8")
    url = _listener_url("worker_alpha", tmp_path)
    assert url == "http://127.0.0.1:8701"


def test_listener_url_profile_env_port_expands_references(tmp_path, monkeypatch):
    """The other profile's .env is read the way its own gateway reads it: ${VAR} expanded."""
    monkeypatch.delenv("GATEWAY_MULTIPLEX_PROFILES", raising=False)
    monkeypatch.setattr(_cfg_mod, "load_config", dict)
    monkeypatch.setattr(_web_server_cron, "_cron_default_profile", lambda: "default")
    (tmp_path / ".env").write_text("WORKER_PORT=8702\nAPI_SERVER_PORT=${WORKER_PORT}\n", encoding="utf-8")
    url = _listener_url("worker_alpha", tmp_path)
    assert url == "http://127.0.0.1:8702"


def test_listener_url_multiplex_profile_prefix(tmp_path, monkeypatch):
    """Multiplex mode: a non-default profile routes through the default
    gateway's port with the /p/<profile>/ prefix mirror."""
    monkeypatch.delenv("API_SERVER_PORT", raising=False)
    monkeypatch.setenv("GATEWAY_MULTIPLEX_PROFILES", "1")
    monkeypatch.setattr(_cfg_mod, "load_config", dict)
    url = _listener_url("worker_alpha", tmp_path)
    assert url == "http://127.0.0.1:8642/p/worker_alpha"


def test_listener_url_multiplex_reads_port_from_default_listener(tmp_path, monkeypatch):
    """Multiplex mode: only the DEFAULT profile's api_server is bound, so a
    secondary's URL must use the default home's port — not the
    secondary's own config.yaml/.env port, which nothing listens on
    (PR #84755). Real config files, real load_config()."""
    default_home = tmp_path / "root"
    worker_home = default_home / "profiles" / "worker_alpha"
    default_home.mkdir()
    worker_home.mkdir(parents=True)
    (default_home / "config.yaml").write_text(
        "gateway:\n  multiplex_profiles: true\n"
        "platforms:\n  api_server:\n    extra:\n      port: 8650\n",
        encoding="utf-8",
    )
    (worker_home / "config.yaml").write_text(
        "platforms:\n  api_server:\n    enabled: false\n    extra:\n      port: 8702\n",
        encoding="utf-8",
    )
    (worker_home / ".env").write_text("API_SERVER_PORT=8701\n", encoding="utf-8")
    monkeypatch.setenv("HERMES_HOME", str(default_home))
    monkeypatch.delenv("API_SERVER_PORT", raising=False)
    monkeypatch.delenv("GATEWAY_MULTIPLEX_PROFILES", raising=False)
    monkeypatch.setattr(_web_server_cron, "_cron_default_profile", lambda: "default")

    url = _listener_url("worker_alpha", worker_home)

    assert url == "http://127.0.0.1:8650/p/worker_alpha"
    # Forcing the retired opt-out off no longer restores per-profile routing: multiplex-only
    # means the secondary has no listener of its own, so a URL aimed at its port would
    # reach nothing. The /p/<profile>/ mirror on the default listener is the only live target.
    monkeypatch.setenv("GATEWAY_MULTIPLEX_PROFILES", "0")
    assert _listener_url("worker_alpha", worker_home) == (
        "http://127.0.0.1:8650/p/worker_alpha"
    )
