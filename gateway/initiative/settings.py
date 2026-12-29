from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class Settings:
    enabled: bool = False
    sources: frozenset[str] | None = None
    urgent_in_quiet_hours: bool = False

    def allows(self, source: str) -> bool:
        return self.sources is None or source in self.sources


def settings_from(cfg) -> Settings:
    section = cfg.get("proactive") if isinstance(cfg, Mapping) else None
    section = section if isinstance(section, Mapping) else {}
    listed = section.get("sources")
    sources = frozenset(str(name).strip() for name in listed if str(name).strip()) \
        if isinstance(listed, (list, tuple)) and listed else None
    return Settings(enabled=section.get("initiative") is True, sources=sources,
                    urgent_in_quiet_hours=section.get("urgent_in_quiet_hours") is True)


def load_settings(home) -> Settings:
    from hermes_cli.config_effective import load_user_config_effective
    return settings_from(load_user_config_effective(Path(home) / "config.yaml", want_deepcopy=False))
