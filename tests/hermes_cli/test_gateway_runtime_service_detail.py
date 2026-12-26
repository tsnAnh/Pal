"""A refused service binding names the check that failed (#146763).

``service_identity_unverified`` covered every failing check. The reason code stays the stable
contract; ``detail`` carries the check and the child's own output, which Desktop prints after the code.
"""
import json
import os
from pathlib import Path
import sys
import time

import pytest


@pytest.mark.platforms("linux")
@pytest.mark.parametrize("case,needles", [
    ("dynamic_user", ["DynamicUser"]),
    ("wrong_command", ["echo"]),
    ("environment_unreadable", ["show-environment exited 3", "Failed to connect to bus"]),
])
def test_ensure_reports_which_unit_check_failed(case, needles, tmp_path, monkeypatch):
    from hermes_cli import gateway as gw
    from hermes_cli import gateway_runtime as runtime
    from hermes_cli.gateway_runtime_service import service_suffix

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    home = tmp_path / "custom root"
    home.mkdir(mode=0o700)
    monkeypatch.setenv("HERMES_HOME", str(home))
    unit = tmp_path / ".config/systemd/user" / f"hermes-gateway-{service_suffix(home)}.service"
    unit.parent.mkdir(parents=True)
    unit.write_text("[Service]\n", encoding="utf-8")
    command = "/bin/echo hermes_cli.main gateway run" if case == "wrong_command" else (
        f"{sys.executable} -m hermes_cli.main gateway run")
    props = dict(LoadState="loaded", ActiveState="inactive", SubState="dead", UnitFileState="enabled",
                 User=str(os.getuid()), DynamicUser="yes" if case == "dynamic_user" else "no",
                 Environment=f'"HERMES_HOME={home}" "HERMES_SUPERVISED_CHILD=1"',
                 EnvironmentFiles="", PassEnvironment="", UnsetEnvironment="", PAMName="",
                 RootDirectory="", RootImage="", ExecStartPre="", ExecCondition="", DropInPaths="",
                 ExecStart=f"{{ path={command.split()[0]} ; argv[]={command} ; ignore_errors=no ; }}")
    (tmp_path / "effective.json").write_text(json.dumps({
        "props": props, "env_fails": case == "environment_unreadable"}), encoding="utf-8")
    supervisor = tmp_path / "inert-supervisor"
    supervisor.write_text(
        "#!" + sys.executable + "\nimport json,sys\nfrom pathlib import Path\n"
        + f"d=json.loads((Path({str(tmp_path)!r})/'effective.json').read_text())\n"
        + "if 'show-environment' in sys.argv:\n"
        + " if d['env_fails']: sys.stderr.write('Failed to connect to bus: No medium found\\n'); sys.exit(3)\n"
        + "elif 'show' in sys.argv:\n"
        + " if '--user' in sys.argv: print('\\n'.join(k+'='+v for k,v in d['props'].items()))\n"
        + " else: print('LoadState=not-found')\n"
        + "elif 'start' not in sys.argv: sys.exit(91)\n", encoding="utf-8")
    supervisor.chmod(0o700)
    monkeypatch.setattr(gw, "_systemctl_cmd", lambda system=False: [str(supervisor)] + ([] if system else ["--user"]))

    result = runtime.ensure_gateway_runtime(home, timeout=3.0)

    assert result.reason_code == "service_identity_unverified"
    assert all(needle in result.detail for needle in needles), result.detail
