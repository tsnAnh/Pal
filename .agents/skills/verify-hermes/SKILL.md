---
name: verify-hermes
description: Drive the real Hermes engine from this checkout (the `hermes` CLI and classic REPL, one-shot `-z` and `chat -q`, `hermes serve` with its JSON-RPC gateway, slash commands, sessions, config) in an isolated sandbox against the repo's fake LLM, and capture proof. Use after any change under cli.py, hermes_cli/, agent/, tui_gateway/, gateway/ or hermes_state*.py that a CLI user or a gateway client can see, before reporting the change done. Not for apps/apple (verify-ios), the Ink TUI, or real providers.
---

# verify-hermes
Drives the `hermes` CLI (one-shot, REPL, config and sessions) and `hermes serve` (JSON-RPC) in a disposable `HERMES_HOME` against a fake provider. Nothing touches `~/.hermes` or a real provider. `hv` below means `.agents/skills/verify-hermes/scripts/hv`; run `hv --help` for the commands. Read `features/README.md` first.

## Run

Needs `.venv/bin/python` (from `source ./activate`), `node` 26 or newer and `tmux`. If `.venv` is missing, stop and ask.

```bash
R=$(.agents/skills/verify-hermes/scripts/hv up)           # add --serve for hermes serve
hv doctor $R   # read-only; run first, exit 1 on any FAIL
hv hermes $R -- -z "say hi"
hv down $R      # after every run, failed ones included
```

Put `--` before Hermes flags. The doctor version line carries `.dirty` on an uncommitted tree (expected); a mismatching hash means the run is not driving this checkout. Never use `hermes serve --stop` or `--status`: they act on every Hermes web server on the machine. Never kill by process name.

## Evidence

Everything lands in `test-results/verify-hermes/<run-id>/`.

Proof standards:

- Exercise the real user path: the CLI command, the typed REPL input, the public RPC method. Never import `hermes_state` or call an internal setter to arrange the result.
- Capture the action and the resulting state. For a turn that means the typed input or command, the visible reply, and a second view of the stored result (`hermes sessions list`, `session.list`, `mock-prompts`).
- Verify side effects alongside what is visible: the session row exists with the expected source and preview, the provider received the prompt, the config file holds the value.
- Assert the first prompt the provider receives with `startswith` or `contains`. A fresh home can append a "first message ever" system note to the first user message (seen over JSON-RPC).
- `hermes doctor` inside the sandbox reports the mock `custom_providers` entry and a missing `~/.local/bin/hermes` symlink. Both are harness noise, not product bugs.

Report a path you could not drive with the command you tried and the unmet precondition. Do not report it as verified through a different entry point.

## Not covered

The Ink TUI (`hermes --tui`), messaging gateway platforms (`hermes gateway run`), cron and kanban execution, the dashboard web UI, real model providers, and tool-calling turns beyond the mock's scripted triggers. Desktop and iOS have their own skills. For the cron scheduler's restart-safe dispatch use `verify-cron-occurrences`.
