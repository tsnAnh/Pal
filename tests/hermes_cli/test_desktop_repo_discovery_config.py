from hermes_cli.config import DEFAULT_CONFIG
from hermes_cli.web_server_config import CONFIG_SCHEMA


def test_desktop_repo_discovery_defaults_are_opt_in_by_root():
    desktop = DEFAULT_CONFIG["desktop"]

    assert desktop["repo_scan_enabled"] is True
    # Empty roots are deliberately safe: Desktop does not infer a home-wide
    # search. Users must explicitly configure roots or use session projects.
    assert desktop["repo_scan_roots"] == []
    assert desktop["repo_scan_exclude_paths"] == []


def test_desktop_repo_discovery_keys_are_in_generated_schema():
    assert CONFIG_SCHEMA["desktop.repo_scan_enabled"]["type"] == "boolean"
    assert CONFIG_SCHEMA["desktop.repo_scan_roots"]["type"] == "list"
    assert CONFIG_SCHEMA["desktop.repo_scan_exclude_paths"]["type"] == "list"


def test_a_config_still_carrying_the_retired_desktop_launch_keys_loads(tmp_path, monkeypatch):
    from hermes_cli.config import load_config

    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    (tmp_path / "config.yaml").write_text(
        "desktop:\n  electron_flags: ['--ozone-platform=x11']\n  disable_gpu: true\n"
        "  password_store: basic\n  manage_launcher_entry: false\n  font_family: Atkinson\n"
        "  repo_scan_roots: ['/work']\n", encoding="utf-8")

    desktop = load_config()["desktop"]

    assert desktop["repo_scan_roots"] == ["/work"]
    assert desktop["repo_scan_enabled"] is True
