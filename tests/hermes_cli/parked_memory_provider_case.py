"""A parked memory provider's enable notice, followed from another shell, re-enables it only in the
home the notice names."""

from tests.fixtures.child_env import hermes_child_env

_INIT = """
import json
from pathlib import Path

from agent.memory_provider import MemoryProvider

_ROOT_KEYS = {"baseUrl"}


def _read(home):
    path = Path(home) / "ownprov.json"
    return path, (json.loads(path.read_text(encoding="utf-8")) if path.exists() else {})


class OwnProv(MemoryProvider):
    name = "ownprov"

    def is_available(self):
        return True

    def initialize(self, session_id, **kwargs):
        pass

    def get_tool_schemas(self):
        return []

    def read_config_fields(self, hermes_home):
        _path, cfg = _read(hermes_home)
        block = (cfg.get("hosts") or {}).get("hermes") or {}
        values = {**{k: v for k, v in cfg.items() if k in _ROOT_KEYS}, **block}
        return {"values": values, "placeholders": {"workspace": "hermes", "aiPeer": "hermes"}}

    def write_config_fields(self, values, hermes_home):
        path, cfg = _read(hermes_home)  # a file that does not parse raises JSONDecodeError: no write
        block = cfg.setdefault("hosts", {}).setdefault("hermes", {})
        for key, value in values.items():
            target = cfg if key in _ROOT_KEYS else block
            if value is None:
                target.pop(key, None)
            else:
                target[key] = value
        path.write_text(json.dumps(cfg), encoding="utf-8")


def register(ctx):
    ctx.register_memory_provider(OwnProv())
"""

_SCHEMA = """
from plugins.memory.config_schema import (
    KIND_BOOL, KIND_SECRET, KIND_TEXT, STORAGE_PROVIDER, ProviderConfigSchema, ProviderField,
)

CONFIG_SCHEMA = ProviderConfigSchema(
    name="ownprov",
    label="Provider-owned storage",
    storage=STORAGE_PROVIDER,
    fields=(
        ProviderField(key="apiKey", label="API key", kind=KIND_SECRET, description="", env_key="OWNPROV_API_KEY"),
        ProviderField(key="baseUrl", label="Base URL", kind=KIND_TEXT, description=""),
        ProviderField(key="workspace", label="Workspace", kind=KIND_TEXT, description=""),
        ProviderField(key="saveMessages", label="Save messages", kind=KIND_BOOL, description="", default="true"),
    ),
)
"""

def _park(home, spelling, provider=None):
    import hermes_yaml as yaml

    path = home / "config.yaml"
    config = (yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else None) or {}
    config.setdefault("plugins", {})["disabled"] = [spelling]
    if provider:
        config.setdefault("memory", {})["provider"] = provider
    path.write_text(yaml.safe_dump(config), encoding="utf-8")


_NATIVE, _NATIVE_WORK, _CUSTOM, _CUSTOM_WORK, _LOOSE = (
    ".hermes", ".hermes/profiles/work", "custom", "custom/profiles/work", ".hermes/loose-home")


def run_enable_command_case(tmp_path, monkeypatch, inspected, launch, shell, sticky):
    import re
    import subprocess
    import sys
    from pathlib import Path

    import hermes_yaml as yaml
    from hermes_constants import reset_hermes_home_override, set_hermes_home_override
    from plugins.memory import parked_provider_notice

    homes = [tmp_path / rel for rel in (_NATIVE, _NATIVE_WORK, _CUSTOM, _CUSTOM_WORK, _LOOSE)]
    for home in homes:
        plugin_dir = home / "plugins" / "ownprov"
        plugin_dir.mkdir(parents=True)
        for file, text in (("__init__.py", _INIT), ("config_schema.py", _SCHEMA), ("plugin.yaml", "name: ownprov\n")):
            (plugin_dir / file).write_text(text, encoding="utf-8")
        _park(home, "ownprov", provider="ownprov")
        (home / ".env").write_text(f"OWNPROV_API_KEY={home.name}-key\n", encoding="utf-8")
    if sticky:
        for root in (_NATIVE, _CUSTOM):
            (tmp_path / root / "active_profile").write_text(f"{sticky}\n", encoding="utf-8")
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / launch))
    token = set_hermes_home_override(tmp_path / inspected)
    try:
        notice = parked_provider_notice("ownprov")
    finally:
        reset_hermes_home_override(token)
    assert "external memory is off" in notice, notice
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}

    # A shell somewhere else follows the notice: its own HERMES_HOME (or none), with HERMES_HOME set when told to.
    repo = Path(__file__).resolve().parents[2]
    env = hermes_child_env(lambda k: not k.startswith("HERMES_"))
    env.update(HOME=str(tmp_path), PYTHONPATH=str(repo), **({"HERMES_HOME": str(tmp_path / shell)} if shell else {}))
    told = re.search(r"with HERMES_HOME set to (.+)\.$", notice)
    if told:
        env["HERMES_HOME"] = told.group(1)
    command = re.search(r"`hermes (.+?)`", notice).group(1).split()
    run = subprocess.run([sys.executable, "-m", "tests.hermes_cli.parked_provider_cli", *command], cwd=repo, env=env,
                         capture_output=True, text=True, timeout=120, check=False)

    assert run.returncode == 0, (notice, run.stdout, run.stderr)
    target = tmp_path / inspected / "config.yaml"
    assert "ownprov" not in (yaml.safe_load(target.read_text(encoding="utf-8"))["plugins"].get("disabled") or ()), notice
    assert {p: data for p, data in before.items() if p != target} == {
        p: p.read_bytes() for p in before if p != target}, notice  # every other config, secret and sticky file
