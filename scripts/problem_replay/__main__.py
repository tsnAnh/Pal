from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .group import merge
from .report import Missing, Report, from_file, from_store
from .run import REPO, Outcome, run_case

EXIT_GREEN, EXIT_RED, EXIT_CANNOT_REPLAY, EXIT_ERROR = 0, 1, 2, 3


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m scripts.problem_replay",
        description="Replay stored problem reports as tests. Exit 1: red, the problem reproduced. Exit 0: green, "
                    "it did not reproduce on this tree. Exit 2: a report cannot be replayed (never counted as "
                    "reproduced). Exit 3: the run itself failed.")
    parser.add_argument("--report", type=int, action="append", default=[], metavar="N",
                        help="report number in this machine's private store (repeat for several)")
    parser.add_argument("--file", type=Path, action="append", default=[], metavar="PATH",
                        help="a stored report or black box exported to a file")
    parser.add_argument("--tree", type=Path, default=REPO, help="checkout to run the case on (default: this one)")
    parser.add_argument("--keep", type=Path, metavar="DIR", help="also write each merged case to DIR")
    parser.add_argument("--build-only", action="store_true", help="build the cases, run nothing")
    parser.add_argument("--json", action="store_true", help="print the outcome as JSON")
    return parser


def _read(args: argparse.Namespace) -> tuple[list[Report], list[tuple[str, Missing]]]:
    reports: list[Report] = []
    unreadable: list[tuple[str, Missing]] = []
    readers = [(str(n), lambda n=n: from_store(n)) for n in args.report] + \
              [(p.name, lambda p=p: from_file(p)) for p in args.file]
    for ref, read in readers:
        try:
            reports.append(read())
        except Missing as missing:
            unreadable.append((ref, missing))
    return reports, unreadable


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if not args.report and not args.file:
        _parser().error("give at least one --report or --file")
    reports, unreadable = _read(args)
    groups, unreplayable = merge(reports)
    outcome: list[dict] = [{"reports": [ref], "status": "cannot-replay", "missing": m.part, "why": m.why}
                           for ref, m in unreadable]
    outcome += [{"reports": [u.ref], "status": "cannot-replay", "missing": u.missing.part, "why": u.missing.why}
                for u in unreplayable]
    codes = {EXIT_CANNOT_REPLAY} if outcome else set()
    for group in groups:
        entry = {"reports": group.refs, "case": group.case.id, "layer": group.case.layer.value,
                 "approximations": list(group.case.approximations)}
        if args.keep:
            entry["written"] = str(group.case.write(args.keep))
        if args.build_only:
            entry["status"] = "built"
        else:
            result = run_case(group.case, args.tree)
            entry["status"], entry["detail"] = result.outcome.value, result.detail
            codes.add({Outcome.GREEN: EXIT_GREEN, Outcome.RED: EXIT_RED, Outcome.ERROR: EXIT_ERROR}[result.outcome])
        outcome.append(entry)
    _print(outcome, args.json)
    return next((code for code in (EXIT_ERROR, EXIT_RED, EXIT_CANNOT_REPLAY) if code in codes), EXIT_GREEN)


def _print(outcome: list[dict], as_json: bool) -> None:
    if as_json:
        print(json.dumps(outcome, indent=2))
        return
    for entry in outcome:
        refs = ",".join(entry["reports"])
        if entry["status"] == "cannot-replay":
            print(f"CANNOT REPLAY report {refs}: missing {entry['missing']}: {entry['why']} (not counted as reproduced)")
            continue
        word = {"red": "RED", "green": "GREEN", "error": "ERROR", "built": "BUILT"}[entry["status"]]
        note = f" ({entry['detail']})" if entry.get("detail") else ""
        merged = f" [{len(entry['reports'])} reports merged]" if len(entry["reports"]) > 1 else ""
        print(f"{word} {entry['case']} on reports {refs}{merged}{note}")
        for approximation in entry["approximations"]:
            print(f"  approximation: {approximation}")


if __name__ == "__main__":
    sys.exit(main())
