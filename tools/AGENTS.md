# tools/ + toolsets.py + model_tools.py — model tools

Applies on top of the root `AGENTS.md`.

## Registry and discovery

A tool that hands the model pixels returns its image path through `vision_tools._native_tool_result_images` — never a
private vision check.

## Adding a core tool

`_HERMES_CORE_TOOLS` is the default bundle every platform's base toolset inherits, not dead code.

Rules for tool code:
- **`check_fn` answers reachability/opt-in for the profile it runs under, never surface.** Results
  are TTL-cached in `registry.py::_check_fn_cache` keyed by `hermes_home_key()`, and one process
  serves many sessions AND many profiles: a probe reads credentials through
  `agent.secret_scope.get_secret`, never bare `os.getenv` (that answers with the launch profile's
  `.env` for everyone).
- **`_last_resolved_tool_names`** is a process-global in `model_tools.py`; `delegate_tool_child_run.py`
  saves/restores it around child runs — readers may see it stale mid-delegation.
- New tools integrate with existing setup UX (`hermes tools`, `hermes setup`, auto-install) rather
  than a raw env var; secrets go in `OPTIONAL_ENV_VARS` (`hermes_cli/AGENTS.md`).

## Browser runtime

`browser_tool.py` and `browser_tool_install.py` are frozen old-updater stubs only (see their
docstrings); never grow them.

## Backends and providers inside tools/

Remote-backend file visibility problems are fixed at the mount, not by adding a tool.

Put new native-vision embed-cost rules in `vision_tools_history_budget.py`, never a second counter in a tool.

`os.environ.copy()` / `dict(os.environ)` pins the launch profile for a child process;
contextvars do not cross process boundaries, so resolve before `Popen`. A child's
`UnscopedSecretError` is a spawn-site bug, never a reason to add environ fallthrough. New threads
from scoped code use `agent.memory_provider.spawn_context_thread` (a bare `threading.Thread`
drops the scope). **MCP trust is a per-profile record:** `mcp_tool_registration.py::
_record_tool_trust_metadata` keys trust on the home; a secondary never adopts the launch profile's trust
for a same-named server.

Never SIGTERM a background process's descendants before the parent: killing
a browser's zygote mid-shutdown turns exit 0 into a SIGTRAP core dump. `_stop_systemd_unit` (scope
teardown, kills the worker cgroup) runs only after that PID kill in `kill()`, or on a parent already
proven dead/recycled (`session.exited`, `_signal_kill` recycled-PID path, checkpoint recovery) —
it is never the first signal a live parent receives.

## Delegation (`tools/delegate_tool.py`)

**Durability:** background
delegation is process-local; work that must survive restart uses `cronjob` or
`terminal(background=True, notify_on_complete=True)`. Every surface that renders `watch_match` must render the `heartbeat` event (`process_registry_notifications.py`, `gateway/run.py::_drain_gateway_watch_events`, `tui_gateway/session_notifications.py::_DEDUP_EXTRA_FIELDS`). **Stop fan-out:** a turn's hard interrupt reaches only
`_active_children`; background units are detached at dispatch and survive it on purpose (Teknium ruling: a
background subagent, `/review` included, is independent of the chat that spawned it). Turn stops — Ctrl+C,
Esc, the Desktop/TUI Stop button, a message that interrupts, `session.interrupt`, ACP `cancel` — never call
`async_delegation.interrupt_for_session`. Only the explicit `/stop` command (gateway busy AND idle paths, CLI
and Desktop process stop) and session close/reset end them. Depth>0 delegations are always synchronous
(`_model_background_value`), so a stop recurses through the child's own `_active_children` fan-out; an
interrupted entry's `summary` is the child's last real assistant text (`_build_result_entry`). API: `website/docs/developer-guide/subagent-lifecycle-api.md`.

## Surface capability is a property of the SESSION, never of the process env

A tool that works only because of *who is on the other end* (desktop panes, in-app browser,
message reactions, Projects) must resolve availability from the **session's own source**, not
from an env var on the backend. Client and backend are separate machines: the desktop app may
drive a locally spawned backend, one over SSH, one behind URL + token, or Hermes Cloud, and
only the first two carry `HERMES_DESKTOP=1`.

- **Ask which identity you mean.** `HERMES_DESKTOP=1` legitimately means "this backend was
  spawned by the app" (cron ticker, web-dist handling). It does NOT mean "a GUI is watching";
  the embedded terminal pane (`hermes --tui` against that backend) is the counterexample.
