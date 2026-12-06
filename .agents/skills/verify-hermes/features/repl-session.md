# REPL session

The classic REPL: banner, prompt, a turn, history, quit, stored session.

## Sub-features

`repl-banner`, `repl-prompt`, `repl-turn`, `repl-history`, `repl-quit`, `repl-persist`.

## How to get to it (user POV)

`hermes` or `hermes --cli`.

## Driving it with hv

Preconditions:

- `R=$(hv up)` and `hv doctor $R` exit 0.
- No other tmux session is attached to this run.

- **Start.** Open the REPL. Run `hv tmux $R start -- --cli` then `hv tmux $R wait 'Welcome to Hermes Agent' --timeout 120`. The banner shows `Hermes Agent v` with this checkout's version, and the screen ends with a `❯ ` prompt and a `☤ mock-model` status bar.
- **Turn.** Send a message. Run `hv tmux $R send "hello repl"` then `hv tmux $R wait 'Hello from the mock inference server' --timeout 90`. The pane shows `❯ hello repl`, a `☤ Hermes` header and the mock reply.
- **History.** Run `hv tmux $R send "/history"` then `hv tmux $R wait 'Conversation History'`. The pane lists `[You #1] hello repl` and `[Hermes #2]` with the mock reply.
- **Capture.** Run `hv tmux $R capture after-history`. The saved screen shows the banner, the turn and the history.
- **Quit.** Run `hv tmux $R send "/quit"` then `hv tmux $R wait 'Resume this session with' --timeout 30`. The pane shows `Messages: 2 (1 user, 0 tool calls)`. `hv doctor $R` reports the tmux process as exited.
- **Stored session.** Run `hv hermes $R -- sessions list`. One row has Preview `hello repl` and Src `cli→local`.

## Gotchas

- `hermes --tui` does not start under this harness. The sandbox disables lazy installs, and the TUI needs the PM-managed `node`. Report the Ink TUI as unverified, do not substitute the REPL.
