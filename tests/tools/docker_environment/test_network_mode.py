import subprocess

import pytest

from terminal_backends import docker as docker_env


def _docker_with_one_stale_container(monkeypatch, *, state: str, network_mode: str):
    monkeypatch.setattr(docker_env, "find_docker", lambda: "/usr/bin/docker")
    monkeypatch.setattr(docker_env, "_get_active_profile_name", lambda: "default")
    calls = []

    def _run(cmd, **kwargs):
        calls.append(list(cmd))
        sub = cmd[1] if len(cmd) > 1 else ""
        out = ""
        if sub == "version":
            out = "Docker version"
        elif sub == "ps":
            out = f"reused-cid\t{state}\n"
        elif sub == "inspect" and "NetworkMode" in cmd[3]:
            out = f"{network_mode}\n"
        elif sub == "inspect" and "{{json .Mounts}}" in cmd:
            out = "[]"
        elif sub == "run":
            out = "fresh-cid\n"
        return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")

    monkeypatch.setattr(docker_env.subprocess, "run", _run)
    return calls


def _subcommands(calls):
    return [c[1] for c in calls if len(c) > 1 and not (c[1] == "run" and "--rm" in c)]


@pytest.mark.parametrize("held, replaced", [
    ("bridge", False), ("default", False), ("container:0123abcd", True), ("pasta", True), ("host", True)])
def test_pinned_network_mode_decides_whether_a_stopped_container_is_reused_after_restart(
        monkeypatch, held, replaced):
    calls = _docker_with_one_stale_container(monkeypatch, state="exited", network_mode=held)

    env = docker_env.DockerEnvironment(image="python:3.11", task_id="pinned-net", network_mode="bridge")

    subs = _subcommands(calls)
    assert ("rm" in subs and "run" in subs) is replaced
    assert ("start" in subs and "run" not in subs) is not replaced
    assert env._container_id == ("fresh-cid" if replaced else "reused-cid")
    if replaced:
        run = next(c for c in calls if c[1:2] == ["run"])
        assert run.count("--network=bridge") == 1


def test_unpinned_container_keeps_whatever_network_mode_it_has(monkeypatch):
    calls = _docker_with_one_stale_container(monkeypatch, state="running", network_mode="container:0123abcd")

    env = docker_env.DockerEnvironment(image="python:3.11", task_id="unpinned-net")

    assert env._container_id == "reused-cid"
    assert "rm" not in _subcommands(calls)


def test_pinned_network_mode_cannot_be_combined_with_an_air_gap(monkeypatch):
    _docker_with_one_stale_container(monkeypatch, state="exited", network_mode="bridge")

    with pytest.raises(RuntimeError, match="contradict"):
        docker_env.DockerEnvironment(image="python:3.11", task_id="air-gap", network=False, network_mode="bridge")
