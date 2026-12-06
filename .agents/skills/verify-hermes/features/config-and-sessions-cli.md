# Config and sessions CLI

Config, sessions, status and doctor from the shell.

## Sub-features

`config-get`, `config-set`, `config-path`, `sessions-list`, `sessions-export`, `status`, `doctor`.

## How to get to it (user POV)

`hermes config`, `hermes sessions`, `hermes status`, `hermes doctor`.

## Driving it with hv

Preconditions:

- `R=$(hv up)` and `hv doctor $R` exit 0.
- One stored session exists: `hv hermes $R -- -z "seed session"` exited 0.

- **Read.** Run `hv hermes $R -- config get model.default`. Stdout is `mock-model`.
- **Path.** Run `hv hermes $R -- config path`. Stdout is `<hermes-home>/config.yaml` where `<hermes-home>` equals `hv path $R hermes-home`.
- **Write.** Run `hv hermes $R -- config set display.skin mono`. Stdout says `Set display.skin = mono` and names the sandbox config path.
- **Read back.** Run `hv hermes $R -- config get display.skin` and `grep -n "skin" "$(hv path $R hermes-home)/config.yaml"`. Stdout is `mono` and the file has `skin: mono` under `display:`.
- **List.** Run `hv hermes $R -- sessions list`. One row has Preview `seed session` and Src `oneshot`.
- **Export.** Run `hv hermes $R -- sessions export "$(hv path $R evidence)/seed.jsonl" --session-id <id from the list>`. Stdout says `Exported 1 session to` the path. The file's first line is JSON with `"source": "oneshot"` and a `system_prompt`.
- **Status.** Run `hv hermes $R -- status`. Stdout has `Model:        mock-model` and `Provider:     custom`.
- **Doctor.** Run `hv hermes $R -- doctor`. The report ends with `Found N issue(s) to address`. The expected harness items are the migrate-config hint, the missing `~/.local/bin/hermes` symlink, missing API keys and the mock `custom_providers` entry.

## Gotchas

- Run these only through `hv hermes`. A bare `hermes config set` in the caller's shell edits the real `~/.hermes`.
