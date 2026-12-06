# plugins/ — plugin kinds, compat contract, in-tree policy

Applies on top of the root `AGENTS.md`.

## Plugins never touch core (Teknium, May 2026)

Plugins live in their own directory and work within the ABCs / hooks / `ctx` surface we provide.
A plugin MUST NOT modify `run_agent.py`, `cli.py`, `gateway/run.py`, `hermes_cli/main.py`, etc.
If it needs a capability the framework lacks, widen the **generic** plugin surface (new hook, new
ctx method) and have the plugin use it — never hardcode plugin-specific logic into core. Plugin setup goes through
`hermes memory setup` → `provider.post_setup(hermes_home, config)`, never a parallel top-level
command.

## What may live in this tree (policy)

- **No new in-tree memory providers (May 2026).** `plugins/memory/` is closed: only the
  `byterover` and `retaindb` directories may exist. Host-side code that
  still needs a provider module resolves it through `plugins.memory.import_provider_module`,
  never a `plugins.memory.<name>` import. New
  backends ship as standalone repos implementing the same `MemoryProvider` ABC, discovered through
  the same path, integrated via `hermes memory setup` / `post_setup()`.
- **Other features that leave core:** core special cases become `PlatformEntry` seams the plugin
  sets (`trusted_inbound`, `display_tier`, `shared_env_prefixes`), never a name check.
- **No new third-party-product plugins (June 2026).** Observability/metrics backends, vendor SaaS
  connectors, analytics dashboards, paid-service tie-ins ship as standalone plugin repos
  (`~/.hermes/plugins/` or pip entry point). Closing such a
  PR is a coupling decision, not a quality judgment.

## Plugin catalog (`plugin-catalog/`, Sep 2026)

Catalog
provenance lives on the installer-owned `.install-metadata.json` record (`catalog` block, sha =
checked-out commit), NEVER in the tree: the in-tree `.hermes-catalog.json` is a convenience copy the
Desktop reads for "Install here"; Python never trusts it (a repo can ship a forged one).
Never add a second name index: bare names resolve through the catalog or error.

## Plugin discovery

**Discovery timing pitfall:** `discover_plugins()` runs only as a side effect of importing
`model_tools.py`. Code that reads plugin state without importing `model_tools.py` first must call
`discover_plugins()` explicitly (idempotent). Never emit `on_plugin_loaded` from an RPC. When a plugin changes a default, add a migration guard keyed
on an "existing config" signal (`_explicitly_configured`) so existing users keep the old default.

**Lifecycle hooks fire under the owning profile's scope, and the caller binds it.**
`on_session_start`/`on_session_end`/`sync_turn`/`shutdown` are invoked from the turn (bound) AND
from eviction, shutdown, `tui_gateway` teardown and cron completion (bound by the caller via
`_run_release_in_profile_scope`, `_session_profile_runtime_scope`, `_profile_cron_scope`). One
process serves several profiles, so a provider never caches `hermes_home` from `initialize()` as
"the" home — key state by the home it is handed per call (`hermes_home_key()`) — and never reads
`os.environ` for credentials (`agent.secret_scope.get_secret`; a `check_fn` too). Background
work starts via `agent.memory_provider.spawn_context_thread`, never a bare `threading.Thread`,
or the worker runs with no scope and fails closed (or writes into the launch profile's tenant).
Platform plugins never mutate `os.environ`: YAML goes to `PlatformConfig.extra` through
`_shared.apply_yaml_bridge`, gates through `platform_gate_env` (`gateway/AGENTS.md`).

## Plugin host boundary (`plugins.isolation: host`)

- **Every user-code import path routes to the host or refuses** — general plugins
  (`plugins_loader`), memory / context engine / cron providers (`load_instance`), model-provider
  profiles (`plugin_host_profiles.py`: credential-free extraction cached by file fingerprint, because
  discovery runs while `hermes_cli.config`/`auth` import; overrides run by name in the host), dashboard
  APIs (ASGI bridge). `plugins/plugin_loader.load_plugin_module` refuses any other synthetic-namespace
  import. A new user-code loader MUST do the same.
- **The isolated party cannot opt out when an operator pins it:** `isolation_mode()` / `host_launcher()`
  read through the managed overlay (`load_config_readonly`), so `/etc/hermes/config.yaml` beats the
  profile's own config. Never switch them to a raw user-config read.
- Plugins stay tenant-unaware: no new API, same `ctx`. Per-profile env comes from
  `served_profile_child_env`, so a host sees only its own profile's secrets.

## Native plugin compatibility contract (summary — canonical text in `website/docs/developer-guide/plugins/index.md`)

Compatibility is a **behavior contract**, not a monolithic `PLUGIN_API_VERSION`, a manifest-wide
native `api:` match, or version literals on unrelated payloads. Documented surfaces stay additive:

- Never remove or rename `PluginContext` methods; new parameters are optional with defaults and
  keyword-only where possible.
- A local schema version exists only for a capability with a wire or persisted contract, and old
  state/config/session replay is preserved or migrated.
- Deprecations: once-per-process warning, documented replacement + migration note, ≥ 2 subsequent
  minor releases before removal.

## Boundary lint (`scripts/boundary_lint.py`)

If nothing listed in `hermes_cli/data/plugin_api.json` fits, add the seam
in its own PR first, naming the plugin that needs it: prefer a `ctx` method or hook; otherwise list
the name in `plugin_api.json` (`module:Name`), regenerate `public-api.md` with
`scripts/gen_plugin_api_docs.py`, document it and add a behavior test. A listed name is published to
every plugin author: never list one just to pass the lint.
`--update` rewrites the whole baseline from the tree, so check that its diff holds only the lines
you meant. Run it for an intended crossing (say why in the PR body), for an import moved to
another file (the baseline counts per importing file), or after removing crossings, so the lower
count sticks. Never run it just to turn CI green.
