# gateway/ — messaging gateway, adapters, delivery

## The gateway has TWO message guards — both must bypass approval/control commands

While an agent is running, an inbound message passes two sequential guards: (1) the **base
adapter** (`platforms/base.py`) queues it in `_pending_messages` when `session_key in
self._active_sessions`; (2) the **runner** (`run.py`/`run_busy.py`) intercepts `/stop`, `/new`,
`/queue`, `/status`, `/approve`, `/deny` before they reach `running_agent.interrupt()`. Any new
command that must reach the runner while the agent is blocked (approval prompts) MUST bypass BOTH
guards and be dispatched inline — never via `_process_message_background()`, which races session
lifecycle.

## Streaming delivery contract (stream-is-the-message adapters)

Adapters with `draft_stream_is_message = True` (relay Slack native streaming) keep ONE cumulative
native stream per turn; the stream IS the final message. Invariants (the other three are pinned by the contract tests), each from a live
duplicate-final incident (NS-658 canary ledger, hermes#85796 / gateway-gateway#210); violating one
re-creates a duplicate or frozen stream:

1. **Draft frames are prefix-stable.** Frame N must be a string prefix of frame N+1. Never mutate
   drafts per tick — no fence-closing (`ensure_closed_code_fences`), cursor suffix, segment-state
   resets at tool boundaries, or mrkdwn conversion. A non-prefix frame forces a whole-snapshot
   re-append ("stacked copies"). The finalize path may still transform the real final.

Contract tests: `tests/gateway/test_stream_final_contract.py` (mutation-checked). Slack ground
truth: `chat.*Stream` speaks STANDARD markdown, not mrkdwn; `stopStream.markdown_text` APPENDS;
`startStream`/`stopStream` are Tier 2 (~20/min). Check `draft_stream_is_message is True` —
MagicMock adapters in older tests auto-create truthy attributes.

## Gateway lifecycle vs. the Desktop app

`hermes serve` (control plane, desktop-spawned child) dies with the app — by design. The messaging
gateway (`gateway run`) SURVIVES the app: the serve backend's `/api/gateway/*` endpoints spawn it
detached (`_spawn_hermes_action` — `start_new_session` / `DETACHED_PROCESS`), so `before-quit`'s
SIGTERM never reaches it and bots keep running. The known breach is the Windows shim-unlock
teardown (`taskkill /T /F` on venv-shim holders, #85265), which exists to let updates proceed and is
replaced by #92091's `pause-for-update`. Do NOT "fix" gateway-dies-with-app by re-parenting the
gateway under the backend, and do NOT "fix" update locks by widening the tree-kill. Gateways stamp
`code_sha`/`code_version` into `gateway_state.json` (`status.py`) so the updater can verify a fleet.

## Profile scope (adapters, turns, and everything between turns)

- Never derive a second answer next to the identity; extend the object. A source copy goes through
  `session_identity.replace_source` so the identity travels with it (`_apply_topic_recovery` does).
- **Intake vs delivery adapter.** `authz_mixin.py::_intake_adapter_for(source)` is the bot that
  RECEIVED the event (live transport ref → relay socket → identity's `transport_profile`); it gates
  intake policy (ignored channels, relay fronting, re-dispatch of a still-live event) and fails
  closed to `None` for a source with no live provenance. `_delivery_adapter_for(source)` is the bot
  that ANSWERS — the receiving bot whenever known, else the unique owner of `(platform,
  runtime_profile)` via `_adapters_for_profile`. Never read `self.adapters[platform]` for a source;
  never add a third resolver.
- **Token locks.** An adapter that connects with a unique credential (bot token, API key) calls
  `acquire_scoped_lock()` from `gateway.status` in `connect()`/`start()` and `release_scoped_lock()`
  in `disconnect()`/`stop()`, so two profiles cannot share one credential. Canonical:
  `plugins/platforms/irc/adapter.py`.
- **`multiplex_profiles: false` is not "no scope ever".** A native hosted room serving a second
  profile flips the process-wide guard (`tui_gateway/launch_profile_policy.py::
  activate_multi_profile_hosting`) inside the gateway process, after the adapters were wired; every
  standalone entry point (`run_turn.py::_profile_scope_for_source`, the primary adapter's message /
  busy / platform-event handlers via `run_adapters.py::_standalone_scoped`) then binds the launch
  profile's OWN scope through `run_turn.py::_standalone_launch_scope` — `.env` over the env frozen at
  activation, never a `.env`-only rebuild (systemd / `op run` keys have no file) and never live
  `os.environ`. Gate a new standalone path on that helper, not on the config flag (#112878).
- **Adapter YAML never reaches `os.environ` under multiplex.** `platforms/_shared.py::
  apply_yaml_bridge` seeds `PlatformConfig.extra` and skips the environ write under a secondary
  profile's scope; gate/allowlist reads go through `platform_gate_env`. A `if not os.getenv(X):
  os.environ[X] = …` bridge is first-profile-wins across the process — test two profiles with
  conflicting flags before touching precedence.
- **One launch-home identity.** "Does this task serve a routed profile?" compares the override
  with `hermes_constants.get_routing_process_hermes_home()` (`agent/secret_scope.py::
  serves_routed_profile` and `_is_process_home`, `tools/environments/local.py::_is_routed_home`,
  `hermes_cli/env_loader.py::_process_hermes_home`), never with `os.environ["HERMES_HOME"]` read
  live: an embedding host that mirrors the served profile into the env var per turn (Hermes
  WebUI) pins its own home with `pin_process_hermes_home()`, and without a pin the resolver is
  `get_process_hermes_home()` unchanged. Do not add another routing decision that compares
  against `get_process_hermes_home()` directly; that resolver is for process-level assets.
