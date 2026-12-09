"""An opt-in Docker computer for profiles that keep their terminal on the host."""
from __future__ import annotations

from pathlib import Path

from hermes_constants import get_hermes_home
from tools.environments.docker import DockerEnvironment, docker_runtime_name, find_docker
from tools.environments.remote_common import run_capture

_environments: dict[Path, DockerEnvironment] = {}


def _user_namespace_args(executable: str) -> list[str]:
    if docker_runtime_name(executable) != "Podman":
        return []
    probe = run_capture([executable, "info", "--format", "{{.Host.Security.Rootless}}"], timeout=15, check=True)
    if probe.stdout.strip() != "true":
        return []
    # Preserve ownership of the host browser profile without chowning it to a
    # subordinate UID. The image starts as guest root, then the desktop execs as pn.
    return ["--userns", "keep-id:uid=1000,gid=1000", "--user", "0:0"]


def environment(image: str, *, create: bool) -> DockerEnvironment | None:
    """Acquire this profile's computer, never its terminal environment."""
    from tools.bot_desktop import runtime, sandbox_computer, sandbox_host

    home = get_hermes_home()
    if not create:
        return _environments.get(home)
    state = runtime.state_dir()
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    with runtime._flocked(state / "container.lock"):
        if cached := _environments.get(home):
            if sandbox_host.marker_sandbox_alive(sandbox_host._owner_identity(cached)):
                return cached
            del _environments[home]
        executable = find_docker()
        if not executable:
            raise RuntimeError("Bot Computer needs Docker or Podman on the gateway host.")
        volumes = sandbox_computer.docker_volumes()
        if len(volumes) != 2:
            raise RuntimeError("The bot's browser profile and shared files could not be mounted safely.")
        env = DockerEnvironment(image=image, task_id="bot-computer", volumes=volumes,
                                persistent_filesystem=True, network_mode=sandbox_host.DESKTOP_NETWORK_MODE,
                                env=sandbox_host.display_env(runtime._profile_name()),
                                extra_args=[*_user_namespace_args(executable), *sandbox_host.desktop_env_args()])
        _environments[home] = env
        return env
