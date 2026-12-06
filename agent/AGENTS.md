# agent/ — AIAgent, turn loop, prompt, compression

## Message-flow invariants (every change is reviewed against these)

- **Prompt caching:** anything that must inject content mid-conversation rides a **user message or
  tool result**, never the system prompt: skill slash commands (`agent/skill_commands.py`) inject as
  a user message; subdirectory `AGENTS.md` hints (`agent/subdirectory_hints.py`) append to the tool
  result.
- **Strict role alternation.** Never two same-role messages in a row; never a synthetic user
  message injected mid-loop. The one exception is `/steer`, delivered as a standalone user row
  after a tool result (`assistant(tool_calls) → tool → user` is legal on every provider path) —
  never smeared onto the already-persisted tool row, which append-only persistence would leave
  divergent from the live request. Cron deliveries live in their own session for this reason.
- **Context files** (`agent/prompt_builder.py`) load from the CWD only at startup and are capped
  (`CONTEXT_FILE_MAX_CHARS` / dynamic cap from the context window / `context_file_max_chars`).
  Never load an install-tree `AGENTS.md` as project context (PR #64611); subdirectory hints reject
  paths outside the working dir so `~/.codex/AGENTS.md` / `~/.claude/CLAUDE.md` never mix in.
- `_last_resolved_tool_names` is a process-global in `model_tools.py`; code reading it may see a
  temporarily stale value during child runs.

## Compression

Compression is the sanctioned cache break — keep it the only one.

## Auxiliary calls

The main-loop `pre/post_api_request` events must NOT fire for aux calls (#79733).

## i18n

Endonyms for bundled ids live in `i18n_languages.py` and must agree with `apps/shared/src/i18n.ts`.

## Secrets

`agent/secret_scope.py::get_secret` fails closed only after `set_multiplex_active(True)`; a new
multi-home host must set it too, or every guard is silently off.

## Tests

Loop/phase tests go in `tests/agent/`; patch the binding the phase actually reads. Assert
message-shape invariants (alternation, byte-stable system prompt) rather than snapshotting prompt
text.
