"""The logon task's ``gateway.vbs`` waits for the gateway and exits with its code (#146976).

The launcher used to ``Run`` the gateway with ``bWaitOnReturn=False``: wscript returned at once, the
task ended "successfully" seconds after logon, and ``RestartOnFailure`` could never see the gateway die.
"""

import pytest

from hermes_cli import gateway_windows
from hermes_cli.gateway_runtime_service_identity import _vbs_identity


def _launcher(tmp_path, monkeypatch, python):
    monkeypatch.setattr(gateway_windows, "_resolve_detached_python", lambda exe: (str(python), tmp_path / "venv", []))
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    return home, gateway_windows._build_gateway_vbs_script(str(python), str(tmp_path), str(home), "")


def _pre_146976(script: str) -> str:
    """The launcher installs made before #146976 still run: the same template, returning at once."""
    lines = script.split("\r\n")
    run = next(i for i, line in enumerate(lines) if line.startswith("code = sh.Run("))
    lines[2] = "Dim sh, env, existing_pp"
    lines[run] = "sh.Run " + lines[run][len("code = sh.Run("):-len(", 0, True)")] + ", 0, False"
    del lines[run + 1:run + 4]
    return "\r\n".join(lines)


@pytest.mark.platforms("any")
def test_both_installer_generations_verify(tmp_path, monkeypatch):
    """The ownership check accepts the waiting launcher AND the one existing installs still run."""
    home, script = _launcher(tmp_path, monkeypatch, tmp_path / "python.exe")
    for text in (script, _pre_146976(script)):
        configured, argv = _vbs_identity(text)
        assert configured == str(home)
        assert argv[0] == str(tmp_path / "python.exe") and argv[-2:] == ["gateway", "run"]


@pytest.mark.platforms("any")
@pytest.mark.parametrize("edit", [
    lambda s: s.replace("WScript.Quit code", "WScript.Quit 0"),
    lambda s: s.replace("If code = 78 Then code = 0", "If code <> 0 Then code = 0"),
    lambda s: s.replace("gateway.pid", "other.pid"),
    lambda s: s.replace("\r\nWScript.Quit code", ""),
])
def test_an_edited_exit_mapping_is_not_the_installers(tmp_path, monkeypatch, edit):
    _home, script = _launcher(tmp_path, monkeypatch, tmp_path / "python.exe")
    with pytest.raises(ValueError):
        _vbs_identity(edit(script))
