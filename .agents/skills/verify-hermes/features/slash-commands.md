# Slash commands

Slash commands in the REPL and over `commands.catalog` / `slash.exec`.

## Sub-features

`slash-help`, `slash-version`, `slash-catalog`, `slash-exec`, `slash-alias`, `slash-unknown`.

## How to get to it (user POV)

`/help`, `/version` at the REPL prompt, or the gateway socket.

## Driving it with hv

Preconditions:

- `R=$(hv up --serve)` and `hv doctor $R` exit 0.

- **REPL help.** Start the REPL with `hv tmux $R start -- --cli` and `hv tmux $R wait 'Welcome to Hermes Agent' --timeout 120`, then run `hv tmux $R send "/help"` and `hv tmux $R wait 'Available Commands'`. The pane lists `── Session ──`, `── Configuration ──`, `/new`, `/model` and `/quit`.
- **REPL version.** Run `hv tmux $R send "/version"` and `hv tmux $R wait 'Install method'`. The pane shows `Hermes Agent v` with the same version as `hv hermes $R -- --version`.
- **REPL alias.** Run `hv tmux $R send "/v"` and `hv tmux $R wait 'Install method' --count 2`. The version block appears a second time.
- **Unknown command.** Run `hv tmux $R send "/nosuchcmd"` and `hv tmux $R wait 'Unknown command /nosuchcmd'`. The pane shows `Unknown command /nosuchcmd — nothing was sent.` and `Type /help for the full list.`, and the `❯ ` prompt is still there.
- **Capture and leave.** Run `hv tmux $R capture slash`, then `hv tmux $R send "/quit"`.
- **Catalog.** Run `hv rpc $R commands.catalog '{}'`. `pairs` contains `/new`, `/help` and `/version` with descriptions, and `categories` names include `Session` and `Info`.
- **Exec.** Create a session with `hv rpc $R session.create '{"cols":120,"source":"cli"}'`, then run `hv rpc $R slash.exec '{"session_id":"<session_id>","command":"/version"}'`. The `output` starts with `Hermes Agent v` and ends with an update line such as `Up to date`.

## Gotchas

- Catalog presence does not mean every surface can run a command. Some are REPL-only and the gateway answers `unsupported_command`. Test the surface you changed.
