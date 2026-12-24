from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

from .case import Case
from .report import Missing, Report
from .scenarios import Finding, replay


@dataclass(slots=True)
class Group:
    fingerprint: str
    finding: Finding
    case: Case
    refs: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class Unreplayable:
    ref: str
    missing: Missing


def fingerprint(finding: Finding, problem: tuple | None) -> str:
    canonical = json.dumps([finding.scenario, finding.signature, problem], sort_keys=True)
    return hashlib.sha256(canonical.encode()).hexdigest()[:12]


def merge(reports: list[Report]) -> tuple[list[Group], list[Unreplayable]]:
    groups: dict[str, Group] = {}
    unreplayable: list[Unreplayable] = []
    for report in reports:
        try:
            finding, case = replay(report.black_box)
        except Missing as missing:
            unreplayable.append(Unreplayable(report.ref, missing))
            continue
        key = fingerprint(finding, report.problem)
        group = groups.setdefault(key, Group(key, finding, case))
        group.refs.append(report.ref)
    taken: set[str] = set()
    for group in groups.values():
        if group.case.id in taken:
            group.case = Case(f"{group.case.id}-{group.fingerprint[:6]}", group.case.layer, group.case.signature,
                              group.case.body, group.case.approximations)
        taken.add(group.case.id)
    return list(groups.values()), unreplayable
