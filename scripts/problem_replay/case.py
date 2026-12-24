from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

CASE_FORMAT = 1

_WORDS = ("amber", "birch", "cedar", "delta", "ember", "fjord", "grove", "harbor", "iris", "juniper")


class Layer(StrEnum):
    TIMELINE = "timeline"
    SERVER = "server"
    TAP = "tap"


def made_up_text(length: int, seed: str = "") -> str:
    offset = int(hashlib.sha256(seed.encode()).hexdigest(), 16) % len(_WORDS) if seed else 0
    words = (_WORDS[(offset + i) % len(_WORDS)] for i in range(length))
    return " ".join(words)[:length].rstrip().ljust(length, ".")


@dataclass(frozen=True, slots=True)
class Case:
    id: str
    layer: Layer
    signature: dict
    body: dict = field(default_factory=dict)
    approximations: tuple[str, ...] = ()

    def to_json(self) -> dict:
        return {"replay": CASE_FORMAT, "id": self.id, "layer": self.layer.value, "signature": self.signature,
                **self.body}

    def write(self, directory: Path) -> Path:
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{self.id}.json"
        path.write_text(json.dumps(self.to_json(), indent=2, sort_keys=True, ensure_ascii=False) + "\n",
                        encoding="utf-8")
        return path


def load(path: Path) -> Case:
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    body = {k: v for k, v in raw.items() if k not in {"replay", "id", "layer", "signature"}}
    return Case(raw["id"], Layer(raw["layer"]), raw["signature"], body)
