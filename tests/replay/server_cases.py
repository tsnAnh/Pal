from __future__ import annotations

import json
from pathlib import Path

import pytest

HERE = Path(__file__).parent


def cases(kind: str) -> list:
    pending = sorted((HERE / "pending").glob("*.json"))
    files = pending or sorted((HERE / "cases").glob("*.json"))
    found = [case for case in (json.loads(path.read_text(encoding="utf-8")) for path in files)
             if case.get("layer") == "server" and case.get("kind") == kind]
    return [pytest.param(case, id=case["id"]) for case in found] or [
        pytest.param(None, id="none", marks=pytest.mark.skip(reason=f"no {kind} replay case"))]


def red(case: dict, why: str) -> None:
    pytest.fail(f"replay red: {case['id']}: {why}", pytrace=False)
