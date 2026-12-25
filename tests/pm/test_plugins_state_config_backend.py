"""PM's dependency runtime reads a home's plugin selection from the local file whatever backend the
environment selects (#122509): reading it there must not fail closed."""
import pytest

from pm import plugins_state


@pytest.fixture
def unprovided_home(tmp_path, monkeypatch):
    from hermes_cli import config_backend
    home = tmp_path / "home"
    home.mkdir()
    (home / "config.yaml").write_text("plugins:\n  enabled: [alpha]\n", encoding="utf-8")
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setenv(config_backend.BACKEND_ENV, "remote")
    monkeypatch.setattr(config_backend, "_BOOTSTRAPPED", True)
    return home


def test_pm_runtime_reads_the_local_selection_without_the_backend(unprovided_home, monkeypatch):
    import pm.runtime
    monkeypatch.setattr(pm.runtime, "is_runtime", lambda: True)
    assert plugins_state.read_home_selection(unprovided_home)["plugins"]["enabled"] == ["alpha"]
    assert plugins_state.read_home_selection(unprovided_home / "absent") is None


def test_application_process_reads_the_selection_through_the_backend(unprovided_home):
    from hermes_cli.config_backend import ConfigBackendUnavailable
    with pytest.raises(ConfigBackendUnavailable):
        plugins_state.read_home_selection(unprovided_home)
