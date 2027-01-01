from __future__ import annotations


def build_storage_parser(subparsers) -> None:
    parser = subparsers.add_parser(
        "storage", help="See what uses disk space and free some",
        description="Show disk space by bot and type, preview a clean-up, or find out why something is kept.")
    actions = parser.add_subparsers(dest="storage_action")

    usage = actions.add_parser("usage", help="Space used by each bot and type (default)")
    usage.add_argument("--bot", help="Only this bot")
    usage.add_argument("--json", action="store_true", help="Machine-readable output")
    usage.add_argument("--refresh", action="store_true", help="Measure everything again first")

    clean = actions.add_parser("clean", help="Delete data that rebuilds itself")
    clean.add_argument("--dry-run", action="store_true", help="Show what would be deleted")
    clean.add_argument("--yes", action="store_true", help="Delete without asking")
    clean.add_argument("--json", action="store_true", help="Machine-readable output")

    why = actions.add_parser("why", help="Explain why data is kept")
    why.add_argument("type", nargs="?", help="A type from `hermes storage usage`, for example browser_logins")
    why.add_argument("--bot", help="Only this bot")
    why.add_argument("--json", action="store_true", help="Machine-readable output")

    share = actions.add_parser("share-history", help="Store the history of repeated git clones once")
    share.add_argument("--dry-run", action="store_true", help="Show which projects are stored more than once")
    share.add_argument("--json", action="store_true", help="Machine-readable output")

    def dispatch(args):
        from hermes_cli.storage_cmd import cmd_storage
        return cmd_storage(args)

    parser.set_defaults(func=dispatch)
