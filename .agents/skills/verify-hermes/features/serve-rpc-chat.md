# Serve and JSON-RPC chat

`hermes serve` and its JSON-RPC chat, list and resume.

## Sub-features

`serve-ready`, `rpc-connect`, `rpc-chat`, `rpc-session-list`, `rpc-session-resume`, `rpc-bad-method`.

## How to get to it (user POV)

A client on `ws://<host>:<port>/api/ws`.

## Driving it with hv

Preconditions:

- `R=$(hv up --serve)` and `hv doctor $R` exit 0. Doctor shows `serve owns the sandbox home`.
- `hv serve $R info` prints a non-null `port`.

- **Ready.** Check the backend identity. Run `curl -s http://127.0.0.1:$(hv serve $R info | python3 -c "import json,sys;print(json.load(sys.stdin)['port'])")/api/status`. The JSON has `version` and `hermes_home` equal to `hv path $R hermes-home`.
- **Chat turn.** Run `hv chat $R "hello via rpc"`. Output has a `session_id=` and a `stored_session_id=`, `submit={"status": "streaming"...}`, event types including `message.start`, `message.delta` and `message.complete`, and a `complete=` payload with `"status": "complete"` and the mock reply as `text`. Exit code 0.
- **List.** Run `hv rpc $R session.list '{}'`. One session has `message_count` 2, `model` `mock-model` and `source` `local`, the stored label of a `cli` create.
- **Provider receipt.** Run `hv mock-prompts $R`. An entry starts with `hello via rpc`.
- **Resume.** Take `stored_session_id` from the chat output and run `hv rpc $R session.resume '{"session_id":"<stored id>","cols":120}'`. The result has `stored_session_id` equal to that id, `message_count` 2, and `messages` with the user text then the mock reply.
- **Error path.** Run `hv rpc $R no.such.method '{}'`. Exit code 5 and the printed result is an `error` object with a numeric `code`, and a follow-up `hv rpc $R session.list '{}'` still succeeds.

## Gotchas

- `session.list` is a human-facing window over the sessions the gateway owns. Sessions made by `hermes -z` or the REPL show in `hermes sessions list`, and may not show in `session.list`. Cross-check each surface with its own command.
