from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

NAME = "release-result.json"


@dataclass(frozen=True, slots=True)
class Result:
    fix: str
    reports: tuple[int, ...]
    builds: dict[str, str] = field(default_factory=dict)
    failed: str | None = None
    held: str | None = None

    def write(self, path: Path) -> None:
        path.write_text(json.dumps({"fix": self.fix, "reports": list(self.reports), "builds": self.builds,
                                    "failed": self.failed, "held": self.held}, sort_keys=True) + "\n", encoding="utf-8")
