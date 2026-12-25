"""The migration needs the file config backend: its backups, rollback and ``--restore`` cover config.yaml only.

With another config backend selected an apply would write the ``webapp.*`` settings there while a rollback
or ``--restore`` puts back only the local file. The apply refuses (exit 3) before any change instead, and
says why.
"""

from __future__ import annotations

import pytest

from hermes_cli import config_backend as cb
from hermes_cli import gateway_migrate_backends_apply as engine
from tests.hermes_cli.test_gateway_migrate_backends_apply import FakeHost, _args, _config_files, _nothing_applied


class _OtherBackend(cb.FileBackend):
    name = "elsewhere"


@pytest.fixture
def other_backend(home, monkeypatch):
    backend = _OtherBackend()
    monkeypatch.setattr(cb, "_backend_for", lambda kind: backend)


def test_a_non_file_config_backend_is_refused_before_any_change(home, other_backend, capsys):
    host = FakeHost(home)
    before = _config_files(home)

    code = engine.cmd_apply(host, _args())

    out = capsys.readouterr().out
    assert code == engine.EXIT_BLOCKED, out
    _nothing_applied(host, home, before)
    assert host.old == {"enabled": True, "active": True}
    assert "HERMES_CONFIG_BACKEND=elsewhere" in out and "file config backend" in out, out


@pytest.mark.parametrize("as_json", [False, True])
def test_detach_refuses_a_non_file_config_backend_before_spawning(home, other_backend, capsys, monkeypatch, as_json):
    """The background run gets only HERMES_HOME and PATH, so it would not see HERMES_CONFIG_BACKEND and would
    migrate the local files: the command the user typed refuses (exit 3) and starts nothing."""
    host = FakeHost(home)
    before = _config_files(home)

    code = engine.cmd_apply(host, _args(detach=True, json=as_json))

    out = capsys.readouterr().out
    assert host.spawned == [] and host.calls == [], out
    assert code == engine.EXIT_BLOCKED, out
    assert "file config backend" in out and _config_files(home) == before
    assert not engine.manifest_path(home).exists()
