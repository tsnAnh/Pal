from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from scripts.problem_replay.case import Case, Layer, load
from scripts.problem_replay.run import Outcome, Result, run_case


@dataclass(frozen=True, slots=True)
class Proof:
    ok: bool
    why: str


def prove(cases: Sequence[str], before: Path, after: Path, run: Callable[[Case, Path], Result] = run_case) -> Proof:
    """Every case is red on *before* (the tree without the fix) and green on *after* (the merge)."""
    if not cases:
        return Proof(False, "the fix carries no replay case")
    for name in cases:
        case = load(after / name)
        if case.layer is Layer.TAP:
            return Proof(False, f"{case.id} is a tap replay, which needs a simulator the release gate does not run: "
                                "release this fix by hand")
        for tree, wanted, side in ((before, Outcome.RED, "before the fix"), (after, Outcome.GREEN, "with the fix")):
            got = run(case, tree)
            if got.outcome is not wanted:
                return Proof(False, f"{case.id} is {got.outcome.value}, not {wanted.value}, {side}")
    return Proof(True, f"{len(cases)} replay case(s) red before the fix and green with it")
