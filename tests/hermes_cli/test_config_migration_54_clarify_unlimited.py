"""Pal step 1: clarify questions never time out by default, on Pal's own stamp ``_pal_config_version``.

``_config_version: 60`` once meant this step. Upstream's 60 is another one (the LSP reset), so a file stamped
60 without a Pal stamp is Pal's: upstream 59, Pal 1. Failure cases:

* that file is read as upstream 60, so the LSP reset never runs on it;
* a file from upstream (61 and up), or older than 59, never gets the clarify step;
* a second pass, or a value the user chose, is rewritten;
* one stamp is saved without the other, or an ordinary save adds the Pal stamp to a Pal 60 file and hides
  the owed LSP reset;
* a step or the write fails, and the file claims work that was not done.
"""

import json
from pathlib import Path

import pytest

import hermes_yaml as yaml
from hermes_cli import config, config_migrations
from hermes_cli.config_defaults import DEFAULT_CONFIG
from hermes_cli.config_version_stamp import PAL_CONFIG_VERSION, check_config_version

LATEST = DEFAULT_CONFIG["_config_version"]
OLD_LSP = {"enabled": True, "install_strategy": "auto"}
RESET_LSP = {"enabled": False, "install_strategy": "manual"}


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    return tmp_path


def _write(home, clarify=90, lsp=OLD_LSP, **stamps):
    path = home / "config.yaml"
    path.write_text(json.dumps({**stamps, "agent": {"clarify_timeout": clarify}, "lsp": lsp}), encoding="utf-8")
    return path


def _migrate(path):
    results = config.migrate_config(interactive=False, quiet=True)
    return yaml.safe_load(path.read_text(encoding="utf-8")), results


def _stamps(document):
    return document.get("_config_version"), document.get("_pal_config_version")


@pytest.mark.parametrize(("stamps", "clarify", "lsp", "reached"), [
    ({"_config_version": 60}, 90, RESET_LSP, LATEST),
    ({"_config_version": 59}, 0, RESET_LSP, LATEST),
    ({"_config_version": 53}, 0, RESET_LSP, LATEST),
    ({"_config_version": 61}, 0, OLD_LSP, LATEST),
    ({"_config_version": LATEST + 7}, 0, OLD_LSP, LATEST + 7),
    ({}, 90, RESET_LSP, LATEST),
    ({"_config_version": 60, "_pal_config_version": 1}, 90, OLD_LSP, LATEST),
], ids=["pal-60", "59", "53", "upstream-61", "newer", "unstamped", "upstream-60-pal-1"])
def test_each_starting_state_runs_the_steps_it_owes_once(home, stamps, clarify, lsp, reached):
    path = _write(home, **stamps)
    document, _ = _migrate(path)
    assert _stamps(document) == (reached, PAL_CONFIG_VERSION)
    assert document["agent"]["clarify_timeout"] == clarify
    assert document["lsp"] == lsp

    settled = path.read_bytes()
    _migrate(path)
    assert path.read_bytes() == settled


@pytest.mark.parametrize("version", [53, 59, 61])
@pytest.mark.parametrize("chosen", [0, 30, 600, 3600])
def test_an_explicit_value_is_kept(home, version, chosen):
    document, _ = _migrate(_write(home, clarify=chosen, _config_version=version))
    assert document["agent"]["clarify_timeout"] == chosen
    assert _stamps(document) == (LATEST, PAL_CONFIG_VERSION)


def test_the_old_default_set_again_after_the_step_is_a_choice(home):
    path = _write(home, _config_version=59)
    document, _ = _migrate(path)
    document["agent"]["clarify_timeout"] = 90
    path.write_text(yaml.safe_dump(document), encoding="utf-8")
    assert _migrate(path)[0]["agent"]["clarify_timeout"] == 90


def test_both_stamps_land_in_one_write(home, monkeypatch):
    path = _write(home, _config_version=59)
    replace, seen = config.atomic_config_replace, []

    def recording(*args, **kwargs):
        result = replace(*args, **kwargs)
        seen.append(_stamps(yaml.safe_load(path.read_text(encoding="utf-8"))))
        return result

    monkeypatch.setattr(config, "atomic_config_replace", recording)
    _migrate(path)
    assert seen == [(LATEST, PAL_CONFIG_VERSION)]


def test_an_interrupted_write_leaves_the_old_file(home, monkeypatch):
    path = _write(home, _config_version=60)
    before = path.read_bytes()

    def disk_full(*_args, **_kwargs):
        raise OSError("No space left on device")

    monkeypatch.setattr(config, "atomic_config_replace", disk_full)
    with pytest.raises(OSError, match="No space"):
        config.migrate_config(interactive=False, quiet=True)
    assert path.read_bytes() == before


def _failing(_document, _results, _quiet):
    raise RuntimeError("injected")


@pytest.mark.parametrize(("start", "failing"), [(60, 60), (60, 61), (59, 60), (59, 61)])
def test_a_failed_upstream_step_is_retried_from_where_it_stopped(home, monkeypatch, start, failing):
    path = _write(home, _config_version=start)
    real = config_migrations.MIGRATIONS
    monkeypatch.setattr(config_migrations, "MIGRATIONS",
                        tuple((v, _failing if v == failing else step) for v, step in real))
    document, results = _migrate(path)
    assert results["failed_step"] == failing
    assert check_config_version()[0] == failing - 1
    assert document["agent"]["clarify_timeout"] == 90

    monkeypatch.setattr(config_migrations, "MIGRATIONS", real)
    document, results = _migrate(path)
    assert "failed_step" not in results
    assert _stamps(document) == (LATEST, PAL_CONFIG_VERSION)
    assert document["lsp"] == RESET_LSP
    assert document["agent"]["clarify_timeout"] == (90 if start == 60 else 0)


def test_a_failed_pal_step_is_retried(home, monkeypatch):
    path = _write(home, _config_version=59)
    real = config_migrations.PAL_MIGRATIONS
    monkeypatch.setattr(config_migrations, "PAL_MIGRATIONS", ((1, _failing),))
    document, results = _migrate(path)
    assert results["failed_step"] and _stamps(document) == (LATEST, 0)
    assert config_migrations.migration_due(LATEST, LATEST) is True

    monkeypatch.setattr(config_migrations, "PAL_MIGRATIONS", real)
    document, _ = _migrate(path)
    assert _stamps(document) == (LATEST, PAL_CONFIG_VERSION)
    assert document["agent"]["clarify_timeout"] == 0


def test_an_ordinary_save_does_not_hide_the_steps_a_pal_60_file_owes(home):
    path = _write(home, clarify=0, _config_version=60)
    document = config.load_config()
    document.setdefault("display", {})["skin"] = "mono"
    config.save_config(document)
    assert check_config_version()[0] == 59
    assert _migrate(path)[0]["lsp"] == RESET_LSP


def test_a_file_created_by_a_save_gets_both_stamps(home):
    document = config.load_config()
    document["agent"]["max_turns"] = 77
    config.save_config(document)
    assert _stamps(yaml.safe_load((home / "config.yaml").read_text(encoding="utf-8"))) == (LATEST, PAL_CONFIG_VERSION)
    assert config_migrations.migration_due(*check_config_version()) is False


def test_absent_key_stays_absent_and_inherits_unlimited(home):
    path = home / "config.yaml"
    path.write_text(json.dumps({"_config_version": 53, "agent": {"max_turns": 10}}), encoding="utf-8")
    document, _ = _migrate(path)
    assert "clarify_timeout" not in document["agent"]
    assert config.load_config()["agent"]["clarify_timeout"] == 0


def test_every_owner_of_the_stamps_names_the_last_step():
    example = yaml.safe_load(
        (Path(__file__).resolve().parents[2] / "cli-config.yaml.example").read_text(encoding="utf-8"))
    assert PAL_CONFIG_VERSION == config_migrations.PAL_MIGRATIONS[-1][0]
    assert _stamps(example) == (LATEST, PAL_CONFIG_VERSION)
