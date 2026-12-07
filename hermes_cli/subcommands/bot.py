from __future__ import annotations


def _cmd_bot(args) -> None:
    from hermes_cli.bot_cmd import cmd_bot
    cmd_bot(args)


def build_bot_parser(subparsers) -> None:
    bot_parser = subparsers.add_parser(
        "bot", help="Create bots (isolated profiles with their own model, skills and memory)")
    bot_subparsers = bot_parser.add_subparsers(dest="bot_action")

    bot_create = bot_subparsers.add_parser(
        "create", help="Create a bot that runs on the current model and greets its owner",
        description="Create a new profile as a one-time snapshot of the current model and the provider "
            "plugin that serves it (no credential file is copied). It starts with every currently visible "
            "skill disabled, no MCP servers, no connectors and empty memory, and is never linked to this "
            "profile afterwards. One command does it all: SOUL.md from --soul-file or --description, the "
            "optional --language and --routine, a real first turn that proves the bot runs, and its "
            "greeting in its own Bot Chat. A bot that cannot run is removed and the command exits 1. "
            "Needs the owner's approval in an interactive session when run by an agent. "
            "Do not edit SOUL.md afterwards; pass the persona here.",
        epilog="example: hermes bot create ua-manager --display-name 'UA Manager' "
            "--description 'Tracks Google Ads campaigns' --soul-file persona.md --language Vietnamese "
            "--routine '0 9 * * 1-5' 'Summarise yesterday campaign results' --json")
    bot_create.add_argument("bot_name", help="Bot name (lowercase, alphanumeric)")
    bot_create.add_argument("--display-name", default=None, help="Name shown in the UI (max 64 characters)")
    bot_create.add_argument("--description", default=None, help="One- or two-sentence description of the bot")
    bot_create.add_argument(
        "--soul-file", default=None, metavar="PATH",
        help="Text file whose contents become the bot's SOUL.md, written as part of this one approved create")
    bot_create.add_argument(
        "--language", default=None, metavar="LANGUAGE",
        help="Language the bot answers its owner in (also used for its greeting), e.g. Vietnamese")
    bot_create.add_argument(
        "--routine", nargs=2, action="append", default=None, metavar=("SCHEDULE", "PROMPT"),
        help="A routine the bot starts with, delivered to its Bot Chat (repeatable): a cron expression "
             "or interval, then the prompt it runs")
    bot_create.add_argument(
        "--no-verify", action="store_true",
        help="Skip the first turn and the greeting; the bot may not run until its provider is set up")
    bot_create.add_argument(
        "--json", action="store_true",
        help="Print {\"name\", \"home\", \"first_turn\", \"routines\"} as JSON")

    bot_parser.set_defaults(func=_cmd_bot)
