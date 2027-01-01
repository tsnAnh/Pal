from __future__ import annotations

import json
import sys
from pathlib import Path

_LEVEL_TEXT = {"normal": "plenty of space", "low": "space is getting low", "high": "space is very low",
               "critical": "almost out of space: large new work is refused"}
_FRESH_SECONDS = 900


def format_bytes(size: float) -> str:
    for unit in ("B", "KB", "MB"):
        if size < 1000:
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1000
    return f"{size:.1f} GB"


def _root() -> Path:
    from hermes_constants import get_default_hermes_root
    return get_default_hermes_root()


def _print_json(body) -> int:
    print(json.dumps(body, indent=2))
    return 0


def _owner(name: str) -> str:
    return {"": "shared", "external": "other apps"}.get(name, name)


def _print_types(types: list[dict], indent: str = "    ") -> None:
    for row in types:
        unsure = "" if row["complete"] else "  (could not read everything)"
        print(f"{indent}{format_bytes(row['bytes']):>9}  {row['title']} [{row['key']}]{unsure}")


def _usage(args) -> int:
    from disk_storage.manager import measured_usage
    from disk_storage.report import build_report

    root = _root()
    report = build_report(root, measured_usage(root, fresh_seconds=0 if args.refresh else _FRESH_SECONDS))
    if args.bot:
        report["bots"] = [row for row in report["bots"] if row["profile"] == args.bot]
        if not report["bots"]:
            print(f"Error: there is no bot named {args.bot}. Run `hermes storage usage` to list them.", file=sys.stderr)
            return 1
    if args.json:
        return _print_json(report)
    print(f"Disk: {format_bytes(report['free_bytes'])} free of {format_bytes(report['total_bytes'])}, "
          f"{_LEVEL_TEXT[report['level']]} (keeps {format_bytes(report['floor_bytes'])} free)")
    budget = f" of {format_bytes(report['budget_bytes'])}" if report["budget_bytes"] else ""
    print(f"Hermes uses {format_bytes(report['used_bytes'])}{budget}")
    for bot in report["bots"]:
        limit = f" of {format_bytes(bot['limit_bytes'])}" if bot["limit_bytes"] else ""
        used = format_bytes(bot["bytes"]) if bot["measured"] else "not measured yet"
        print(f"\n  {bot['profile']}: {used}{limit}{'  OVER LIMIT' if bot['over_limit'] else ''}")
        _print_types(bot["types"])
    if args.bot:
        return 0
    for title, key in (("Shared by all bots", "shared"), ("Other apps (not counted above)", "other_apps")):
        if report[key]:
            print(f"\n  {title}")
            _print_types(report[key])
    return 0


def _clean(args) -> int:
    from disk_storage.manager import clean, owner_cleaner
    from disk_storage.report import grouped

    root = _root()
    plan = owner_cleaner(root).plan()
    if args.dry_run or not plan.candidates:
        if args.json:
            return _print_json({"dry_run": True, "bytes": plan.bytes, "items": grouped(plan.candidates)})
        _print_plan(plan, grouped(plan.candidates))
        return 0
    if not args.yes:
        if args.json or not sys.stdin.isatty():
            print("Error: pass --yes to delete, or --dry-run to preview.", file=sys.stderr)
            return 2
        _print_plan(plan, grouped(plan.candidates))
        if input("Delete these? [y/N] ").strip().lower() not in ("y", "yes"):
            print("Nothing was deleted.")
            return 0
    result = clean(root)
    if result.busy:
        print("Error: another clean-up is running. Try again in a few minutes.", file=sys.stderr)
        return 1
    if args.json:
        return _print_json({"dry_run": False, "bytes": result.bytes, "items": grouped(result.freed)})
    for row in grouped(result.freed):
        print(f"  {format_bytes(row['bytes']):>9}  {row['title']} ({_owner(row['profile'])})")
    print(f"Freed {format_bytes(result.bytes)}.")
    return 0


def _print_plan(plan, groups: list[dict]) -> None:
    if not groups:
        print("Nothing to clean up. Run `hermes storage why` to see why data is kept.")
        return
    for row in groups:
        print(f"  {format_bytes(row['bytes']):>9}  {row['title']} ({_owner(row['profile'])})")
    print(f"This would free about {format_bytes(plan.bytes)}. Chats, sign-ins and work files are never deleted.")


def _why(args) -> int:
    from disk_storage.manager import owner_cleaner
    from disk_storage.registry import BY_KEY

    if args.type and args.type not in BY_KEY:
        print(f"Error: unknown type {args.type}. Use one of: {', '.join(sorted(BY_KEY))}", file=sys.stderr)
        return 1
    kept = [row for row in owner_cleaner(_root()).plan().kept
            if (not args.type or row.key == args.type) and (not args.bot or row.owner == args.bot)]
    rows = sorted({(_owner(row.owner), row.title, row.path.name, row.reason) for row in kept})
    if args.json:
        return _print_json([dict(zip(("owner", "title", "name", "reason"), row)) for row in rows])
    for owner, title, name, reason in rows:
        print(f"  {owner}: {title} ({name}): {reason}")
    if not rows:
        print("Nothing is kept for that type.")
    return 0


def _share_history(args) -> int:
    from disk_storage.git_share import find_duplicates, share

    root = _root()
    groups = find_duplicates(root)
    if args.dry_run:
        rows = [{"project": remote, "copies": len(clones), "bytes": sum(row.history_bytes for row in clones),
                 "saves_about": sum(row.history_bytes for row in clones) - max(row.history_bytes for row in clones)}
                for remote, clones in groups.items()]
        if args.json:
            return _print_json(rows)
        for row in rows:
            print(f"  {row['project']}: {row['copies']} copies, {format_bytes(row['bytes'])}, "
                  f"could save up to {format_bytes(row['saves_about'])}")
        if not rows:
            print("No project is stored more than once.")
        return 0
    if groups:
        print("Checking every copy before and after. Large projects can take many minutes.", file=sys.stderr)
    results = share(root, clones=groups)
    if args.json:
        return _print_json([{"path": str(row.path), "saved_bytes": row.saved_bytes, "skipped": row.skipped} for row in results])
    for row in results:
        print(f"  {row.path}: {'skipped, ' + row.skipped if row.skipped else 'shared'}")
    print(f"Saved {format_bytes(max(0, sum(row.saved_bytes for row in results)))}.")
    return 0


_ACTIONS = {"usage": _usage, "clean": _clean, "why": _why, "share-history": _share_history}


def cmd_storage(args) -> int:
    action = getattr(args, "storage_action", None)
    if action is None:
        args.bot, args.json, args.refresh = None, False, False
    return _ACTIONS[action or "usage"](args)
