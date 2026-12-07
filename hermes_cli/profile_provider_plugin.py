"""The provider plugin a new profile's model needs, installed from the launch profile.

A model whose provider comes from a user-installed plugin (``plugins/<name>`` with ``kind:
model-provider``) is ``Unknown provider`` in a profile that lacks that plugin, so ``model.provider``
alone cannot run a turn. This copies exactly that one plugin tree with its install record and
enables it, the way a clone carries it (``profiles._clone_plugins``), never a credential file.
"""
from __future__ import annotations

import copy
import fnmatch
import json
import logging
from pathlib import Path
from typing import Optional

from hermes_cli.profiles import _clone_plugins_ignore, _copytree_keep_junctions
from utils import atomic_write_text

logger = logging.getLogger(__name__)

_INSTALL_RECORDS = ".install-metadata.json"
_CREDENTIAL_NAMES = (".env", ".env.*", "auth.json", "auth.lock", "*.pem", "*.key")


def _credential_free(plugins_root: Path):
    base = _clone_plugins_ignore(plugins_root)

    def ignore(directory: str, names: list[str]) -> set:
        return base(directory, names) | {n for n in names if any(fnmatch.fnmatch(n, p) for p in _CREDENTIAL_NAMES)}
    return ignore


def _provider_manifest(plugins_root: Path, provider: str):
    from hermes_cli.plugins_discovery import scan_directory

    wanted = provider.strip().lower()
    for manifest in scan_directory(plugins_root, "user"):
        if manifest.kind == "model-provider" and manifest.path and wanted in {
                manifest.name.lower(), Path(manifest.path).name.lower()}:
            return manifest
    return None


def _carry_install_record(source_root: Path, target_root: Path, directory: str) -> None:
    def read(root: Path) -> dict:
        try:
            records = json.loads((root / _INSTALL_RECORDS).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return {}
        return records if isinstance(records, dict) else {}

    record = read(source_root).get(directory)
    if record is None:
        return
    records = {**read(target_root), directory: record}
    atomic_write_text(target_root / _INSTALL_RECORDS, json.dumps(records, indent=2, sort_keys=True) + "\n")


def _enable(source_home: Path, profile_dir: Path, key: str) -> None:
    from hermes_cli.config import atomic_config_replace, read_user_config_raw

    def plugins_block(home: Path) -> dict:
        block = read_user_config_raw(home / "config.yaml").get("plugins")
        return block if isinstance(block, dict) else {}

    path = profile_dir / "config.yaml"
    config = read_user_config_raw(path)
    block = plugins_block(profile_dir)
    enabled = [name for name in block.get("enabled") or [] if name != key] + [key]
    entries = block.get("entries") if isinstance(block.get("entries"), dict) else {}
    source_entry = (plugins_block(source_home).get("entries") or {}).get(key)
    if isinstance(source_entry, dict):
        entries = {**entries, key: copy.deepcopy(source_entry)}
    disabled = [name for name in block.get("disabled") or [] if name != key]
    config["plugins"] = {**block, "enabled": enabled, "disabled": disabled, **({"entries": entries} if entries else {})}
    atomic_config_replace(path, config)


def carry_provider_plugin(source_home: Path, profile_dir: Path, provider: Optional[str]) -> Optional[str]:
    """Install into *profile_dir* the user plugin of *source_home* that supplies *provider*; its
    name, or None when the provider is built in or no such plugin is installed there."""
    source_plugins = Path(source_home) / "plugins"
    if not provider or not source_plugins.is_dir():
        return None
    manifest = _provider_manifest(source_plugins, provider)
    if manifest is None:
        return None
    source_dir = Path(manifest.path)
    relative = source_dir.relative_to(source_plugins)
    target_root = Path(profile_dir) / "plugins"
    target = target_root / relative
    if not target.exists():
        _copytree_keep_junctions(source_dir, target, _credential_free(source_plugins))
    if len(relative.parts) == 1:
        _carry_install_record(source_plugins, target_root, relative.name)
    from hermes_cli.plugins_manifest import manifest_key
    _enable(Path(source_home), Path(profile_dir), manifest_key(manifest))
    return manifest.name


def carry_configured_provider_plugin(source_home: Path, profile_dir: Path) -> Optional[str]:
    """:func:`carry_provider_plugin` for the provider *profile_dir*'s own ``model.provider`` names."""
    from hermes_cli.config import read_user_config_raw

    model = read_user_config_raw(Path(profile_dir) / "config.yaml").get("model")
    provider = model.get("provider") if isinstance(model, dict) else None
    return carry_provider_plugin(source_home, profile_dir, provider if isinstance(provider, str) else None)
