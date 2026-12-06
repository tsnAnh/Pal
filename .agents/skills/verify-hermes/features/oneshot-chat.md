# One-shot chat

A single prompt from the shell prints the final answer and stores one session.

## Sub-features

`oneshot-z`, `oneshot-q`, `oneshot-provider`, `oneshot-persist`.

## How to get to it (user POV)

`hermes -z`, `hermes chat -q -Q`.

## Driving it with hv

Preconditions:

- `R=$(hv up)` and `hv doctor $R` exit 0.
- No session exists yet: `hv hermes $R -- sessions list` prints `No sessions found.`

- **Plain reply.** Send one prompt. Run `hv hermes $R -- -z "say hi"`. Exit code 0 and stdout is exactly `Hello from the mock inference server! The full boot chain is working.`
- **Provider receipt.** Check what the provider saw. Run `hv mock-prompts $R`. `receivedPrompts` has an entry that starts with `say hi`.
- **Stored session.** Read the history from a second view. Run `hv hermes $R -- sessions list`. One row has Preview `say hi` and Src `oneshot`.
- **Quiet chat.** Run `hv hermes $R -- chat -q "quiet one" -Q`. Stdout has a line starting `session_id: local-` followed by the mock reply. Exit code 0.

## Gotchas

- An unreachable provider is not a reliable recipe. With the mock killed, `-z` once exited 1 after 17 s with `Error: Gateway connection failed; no local fallback` and another time ran past 240 s. `hv hermes` then exits 124 and records the timeout.
