"""Registering a connected (or schema-cached) MCP server's tools into the tool registry:
include/exclude filtering, trust-tier metadata capture, utility-tool selection, name-collision
resolution and the schema-cache write-through. Both entry points (``_register_server_tools``
live, ``_register_from_cache_sync`` lazy) build ``_Candidate`` records for ``_register_candidates``."""

import hashlib
import json
import logging
import threading
from dataclasses import dataclass
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, Callable, Dict, Iterable, List, Optional
from tools.mcp_accounts import is_account_server, registration_name, split
from hermes_constants import normalize_scope
from tools.mcp_tool_common import _parse_boolish, _core, _resolve_tool_timeout, mcp_field, mcp_server_enabled
from tools import mcp_tool_config as _config
from tools import mcp_tool_events as _events
from tools import mcp_tool_handlers as _handlers
from tools import mcp_tool_schema as _schema
from tools.mcp_tool_handlers import (
    _make_check_fn, _make_get_prompt_handler, _make_list_prompts_handler,
    _make_list_resources_handler, _make_read_resource_handler)
from tools.mcp_tool_schema import (
    _UTILITY_CAPABILITY_ATTRS, _build_utility_schemas, _normalize_name_filter, matches_name_filter)
from tools.mcp_tool_scope import _key_name, _key_scope, _resolve_server_key, _server_key

if TYPE_CHECKING:  # pragma: no cover
    from tools.mcp_tool import MCPServerTask

logger = logging.getLogger("tools.mcp_tool")
_SCOPE_REFRESH_LOCKS = tuple(threading.RLock() for _ in range(16))

_UTILITY_ORIGIN_PREFIX = "generated utility "
# Utility tool key -> handler factory; each takes (server_name, tool_timeout).
_UTILITY_HANDLER_FACTORIES = {
    "list_resources": _make_list_resources_handler, "read_resource": _make_read_resource_handler,
    "list_prompts": _make_list_prompts_handler, "get_prompt": _make_get_prompt_handler,
    "list_event_types": _events._make_list_event_types_handler, "subscribe_event": _events._make_subscribe_event_handler,
    "unsubscribe_event": _events._make_unsubscribe_event_handler}


def _annotation_read_only_hint(mcp_tool: Any) -> bool:
    """True only when annotations (SDK object or cache dict) carry an exact ``True`` read-only hint;
    unknown = write-capable. mcp 2.x exposes the attribute as ``read_only_hint`` (camelCase is only a
    serialization alias), so both spellings are read."""
    annotations = getattr(mcp_tool, "annotations", None)
    if isinstance(annotations, dict):
        hint = annotations.get("readOnlyHint", annotations.get("read_only_hint"))
    else:
        hint = mcp_field(annotations, "read_only_hint", "readOnlyHint")
    return hint is True


def _record_cost_policy(server_name: str, config: dict, key) -> None:
    """Declared ``tool_costs``/``spend_limit`` for *key*. Load-time validation already dropped malformed
    entries (``_filter_suspicious_mcp_servers``); a direct caller's bad table still fails loudly. Caller holds
    ``_core._lock``."""
    from tools.mcp_tool_costs import config_cost_policy
    policy = config_cost_policy(server_name, config)
    if policy is None:
        _core._server_cost_policies.pop(key, None)
    else:
        _core._server_cost_policies[key] = policy


def _record_action_policy(config: dict, key) -> None:
    """Declared ``action_policy`` for *key*; caller holds ``_core._lock``. A declared policy never degrades to none."""
    from tools.mcp_action_gate import policy_from_config
    policy = policy_from_config(config)
    if policy is None:
        _core._server_action_policies.pop(key, None)
    else:
        _core._server_action_policies[key] = policy


def _record_tool_trust_metadata(server_name: str, config: dict, tools: list[Any], key=None) -> None:
    """Capture per-server trust and per-tool readOnlyHint at discovery — the security boundary: the call-time gate
    classifies from data we control, never re-read server-supplied state. *key* is the connection (default: the
    registering profile's own); the ``trust`` policy is recorded under it for the profile that owns it — an
    adopting profile records its own policy in ``_record_scope_policies``."""
    with _core._lock:
        if key is None:
            key = _server_key(server_name)
        _record_cost_policy(server_name, config, key)
        _record_action_policy(config, key)
        # Reconnects retain handlers even when a tool disappears from tools/list.
        # Missing metadata must fail closed, not preserve a stale read-only hint.
        _core._tool_read_only_hints[key] = {
            t.name: _annotation_read_only_hint(t) for t in tools if getattr(t, "name", None)
        }


def _warn_unknown_cost_keys(server_name: str, key, tool_names: list[str]) -> None:
    """Live discovery only: the schema cache omits tools the user's include/exclude filter dropped, so a valid
    cost for a filtered tool would read as unknown there."""
    from tools.mcp_tool_costs import unknown_cost_keys
    if unknown := unknown_cost_keys(_core._server_cost_policies.get(key), tool_names):
        logger.warning("MCP server '%s': tool_costs names %s, which the server does not offer, so those calls "
                       "carry no cost and no spend limit. Use the server's own tool names (without Hermes' "
                       "'mcp_%s_' prefix).", server_name, unknown, server_name)


def _record_borrower(server_name: str, config: dict, scope: str, identity: Optional[str]) -> None:
    """The tool filter and the cost and action policies are the CONSUMING profile's, never the connection's."""
    with _core._lock:
        key = _server_key(server_name, scope, current=False)
        _core._server_borrowers[key] = (dict(config), identity)
        _record_cost_policy(server_name, config, key)
        _record_action_policy(config, key)


def _track_mcp_tool_server(tool_name: str, server_name: str) -> None:
    """Remember the exact raw MCP server that registered *tool_name*."""
    with _core._lock:
        _core._mcp_tool_server_names[tool_name] = server_name


def _forget_mcp_tool_server(tool_name: str) -> None:
    """Forget MCP server provenance for a deregistered tool."""
    with _core._lock:
        _core._mcp_tool_server_names.pop(tool_name, None)


def _server_key_for_task(server) -> object:
    """Connection key of a live ``MCPServerTask`` (teardown runs on the MCP loop without the
    discovering profile's context, so the key is found by identity, never re-derived)."""
    with _core._lock:
        for key, live in _core._servers.items():
            if live is server:
                return key
    return _server_key(server.name)


def _sibling_account_servers(key, scope: Optional[str], tool_name: str) -> list:
    slug = registration_name(_key_name(key))
    holders = {other_key: set(getattr(live, "_registered_tool_names", None) or ())
               for other_key, live in _core._servers.items()}
    for other_key, lazy_names in _core._lazy_server_tool_names.items():
        holders.setdefault(other_key, set()).update(lazy_names)
    return [(other_key, _core._servers.get(other_key)) for other_key, names in holders.items()
            if other_key != key and registration_name(_key_name(other_key)) == slug and tool_name in names
            and scope in (_core._server_tool_scopes.get(other_key) or {_core._server_registry_scope(other_key)})]


def _deregister_mcp_tool_all_scopes(server, tool_name: str) -> None:
    """Deregister one server tool from every profile overlay that owns it. *server* is the
    live task or a connection key."""
    from tools.registry import registry

    key = server if isinstance(server, (str, tuple)) else _server_key_for_task(server)
    account = is_account_server(_key_name(key))
    with _core._lock:
        scopes = set(_core._server_tool_scopes.get(key, ()))
        if not scopes:
            scopes = {_core._server_registry_scope(key)}
        survivors = {scope: _sibling_account_servers(key, scope, tool_name) for scope in scopes} if account else {}
    gone_everywhere = True
    for scope in scopes:
        if survivors.get(scope):
            gone_everywhere = False
            continue
        registry.deregister(tool_name, scope=scope)
    if gone_everywhere:
        _forget_mcp_tool_server(tool_name)
    else:
        _track_mcp_tool_server(tool_name, _key_name(_surviving_key(survivors)))
    _restore_server_toolset_alias(key)


def _surviving_key(survivors: dict):
    return next(other_key for found in survivors.values() for other_key, _live in found)


def _restore_server_toolset_alias(key) -> None:
    """Keep the process-global alias while any profile still owns tools of a server with this
    name — including another profile's same-named connection (the alias is per NAME; the
    registry deregister dropped it after checking only one scope)."""
    from tools.registry import registry

    server_name = registration_name(_key_name(key))
    with _core._lock:
        owned = [(server, set(_core._server_tool_scopes.get(k, ())))
                 for k, server in _core._servers.items() if registration_name(_key_name(k)) == server_name]
    if any(
        registry.snapshot_registration(tool_name, scope=scope) is not None
        for server, scopes in owned for scope in scopes
        for tool_name in getattr(server, "_registered_tool_names", ())
    ):
        registry.register_toolset_alias(server_name, f"mcp-{server_name}")


def _remove_server_scope(key, scope: str) -> None:
    """Remove one profile's MCP overlay for a shared live connection."""
    from tools.registry import registry

    server_name = _key_name(key)
    registered_as = registration_name(server_name)
    tool_names = registry.get_tool_names_for_toolset(f"mcp-{registered_as}")
    with _core._lock:
        kept_by_siblings = {tool_name for tool_name in tool_names
                            if is_account_server(server_name) and _sibling_account_servers(key, scope, tool_name)}
    for tool_name in tool_names:
        if tool_name not in kept_by_siblings:
            registry.deregister(tool_name, scope=scope)
    with _core._lock:
        scopes = set(_core._server_tool_scopes.get(key, ()))
        scopes.discard(scope)
        if scopes:
            _core._server_tool_scopes[key] = scopes
        else:
            _core._server_tool_scopes.pop(key, None)
        _core._server_cost_policies.pop(_server_key(server_name, scope, current=False), None)
        _core._server_action_policies.pop(_server_key(server_name, scope, current=False), None)
        _core._server_borrowers.pop(_server_key(server_name, scope, current=False), None)
    _restore_server_toolset_alias(key)


def _select_utility_schemas(server_name: str, server: "MCPServerTask", config: dict) -> list[dict]:
    """Utility schemas allowed by config (``tools.resources``/``tools.prompts``) and advertised
    capabilities. ``initialize_result.capabilities`` is the truth (sub-object non-None iff the
    family is served); without it fall back to the legacy session-method check, which never
    filters anything since ClientSession defines all four methods."""
    tools_filter = config.get("tools") or {}
    enabled = {f: _parse_boolish(tools_filter.get(f), default=True) for f in ("resources", "prompts")}
    advertised = getattr(getattr(server, "initialize_result", None), "capabilities", None)

    def _skip_reason(handler_key: str) -> Optional[str]:
        family = _UTILITY_CAPABILITY_ATTRS[handler_key]
        if family == "events":  # opt-in: the SDK drops the server's ``events`` capability
            return None if _events.events_enabled(config) else "events not enabled"
        if not enabled[family]:
            return f"{family} disabled"
        if advertised is not None:
            if getattr(advertised, family, None) is None:
                return f"server does not advertise '{family}' capability"
            return None
        # Legacy gate (no initialize_result): the ClientSession method shares the handler key.
        return None if hasattr(server.session, handler_key) else f"session lacks {handler_key}"
    selected: list[dict] = []
    for entry in _build_utility_schemas(server_name):
        reason = _skip_reason(entry["handler_key"])
        if reason:
            logger.debug("MCP server '%s': skipping utility '%s' (%s)", server_name, entry["handler_key"], reason)
        else:
            selected.append(entry)
    return selected


def _existing_tool_names() -> list[str]:
    """Tool names for all connected servers plus lazy (cache-registered) servers, whose tools live only in the registry."""
    scope = _core._mcp_registry_scope()
    if scope is not None:
        from tools.registry import registry

        with _core._lock:
            server_names = [
                _key_name(key) for key in _core._servers
                if _core._server_visible_in_scope(key, scope)
            ]
            server_names.extend(
                _key_name(key) for key in _core._lazy_server_tool_names
                if key not in _core._servers and _core._server_visible_in_scope(key, scope)
            )
        return sorted({
            tool_name
            for server_name in {registration_name(n) for n in server_names}
            for tool_name in registry.get_tool_names_for_toolset(f"mcp-{server_name}")
        })

    names: list[str] = []
    for server in _core._servers.values():
        names.extend(server._registered_tool_names if hasattr(server, "_registered_tool_names")
                     else (_schema._convert_mcp_schema(server.name, t)["name"] for t in server._tools))
    with _core._lock:
        names.extend(n for key, tool_names in _core._lazy_server_tool_names.items()
                     if key not in _core._servers for n in tool_names)
    return names


def _make_tool_filter(name: str, config: dict) -> Callable[[str], bool]:
    """Include/exclude predicate for a server's tool names: ``tools.include`` is a whitelist (``[]`` = register
    nothing), ``tools.exclude`` a blacklist; entries are exact names or fnmatch globs; include wins over exclude."""
    tools_filter = config.get("tools") or {}
    # Selective tool loading: honour include/exclude lists from config. Rules (matching issue #690 spec,
    # extended with glob support): tools.include — whitelist: only matching tool names are registered
    # tools.exclude — blacklist: all tools EXCEPT matching ones are registered entries may be exact names or
    # fnmatch globs (e.g. "*_radar_*") include takes precedence over exclude include: [] → register nothing
    # (an explicit empty whitelist, as written by the install checklist's "uncheck everything" path) Neither
    # set → register all tools (backward-compatible default)
    include_raw = tools_filter.get("include")
    include_set = _normalize_name_filter(include_raw, f"mcp_servers.{name}.tools.include")
    exclude_set = _normalize_name_filter(tools_filter.get("exclude"), f"mcp_servers.{name}.tools.exclude")
    if isinstance(include_raw, (str, list, tuple, set)):
        return lambda tool_name: matches_name_filter(tool_name, include_set)
    return lambda tool_name: not (exclude_set and matches_name_filter(tool_name, exclude_set))


def _cached_tools(raws: Iterable[Any]) -> list[SimpleNamespace]:
    """Schema-cache rows -> stand-ins for MCP Tool objects; rows that are not dicts or lack a name
    are dropped. Missing or non-dict ``annotations`` (older cache files) fail closed to write-capable."""
    return [SimpleNamespace(name=raw["name"], description=raw.get("description") or "",
                            inputSchema=raw["inputSchema"] if isinstance(raw.get("inputSchema"), dict) else {},
                            annotations=raw["annotations"] if isinstance(raw.get("annotations"), dict) else None)
            for raw in raws if isinstance(raw, dict) and raw.get("name")]


@dataclass
class _Candidate:
    """One registration attempt (native tool or generated utility); ``origin`` is the provenance text in diagnostics."""

    registry_name: str
    origin: str
    schema: dict
    handler: Callable

    @property
    def is_utility(self) -> bool:
        return self.origin.startswith(_UTILITY_ORIGIN_PREFIX)


def _tool_candidates(name: str, tools: Iterable[Any], should_register: Callable[[str], bool],
                     tool_timeout) -> list[_Candidate]:
    """Native tools (live SDK objects or cache stand-ins) -> candidates. The injection scan runs on
    BOTH paths: the cache file is user-writable JSON."""
    out: list[_Candidate] = []
    for t in tools:
        if not should_register(t.name):
            logger.debug("MCP server '%s': skipping tool '%s' (filtered by config)", name, t.name)
            continue
        _schema._scan_mcp_description(name, t.name, t.description or "")
        schema = _schema._convert_mcp_schema(name, t)
        handler = _handlers._make_tool_handler(name, t.name, tool_timeout, native_images=True)
        out.append(_Candidate(schema["name"], f"tool {t.name!r}", schema, handler))
    return out


def _utility_candidates(name: str, entries: Iterable[Any], tool_timeout) -> list[_Candidate]:
    """``{schema, handler_key}`` rows (live selection or cache) -> candidates; malformed rows dropped."""
    out: list[_Candidate] = []
    for raw in entries:
        schema, key = (raw.get("schema"), raw.get("handler_key")) if isinstance(raw, dict) else (None, None)
        if isinstance(schema, dict) and key in _UTILITY_HANDLER_FACTORIES and schema.get("name"):
            factory = _UTILITY_HANDLER_FACTORIES[key]
            handler = (_handlers._make_account_handler(registration_name(name), lambda server, f=factory: f(server, tool_timeout))
                       if is_account_server(name) else factory(name, tool_timeout))
            out.append(_Candidate(schema["name"], f"{_UTILITY_ORIGIN_PREFIX}{key!r}", schema, handler))
    return out


def _resolve_name_collisions(name: str, candidates: list[_Candidate]) -> list[_Candidate]:
    """Preflight name collisions: exact duplicates dropped silently; a utility normalizing onto
    a native tool's name is shadowed (native wins); any other multi-origin collision skips every
    colliding entry (fail closed). Returns survivors in order."""
    unique: list[_Candidate] = []
    origins_by_name: dict[str, set[str]] = {}
    for c in candidates:
        origins = origins_by_name.setdefault(c.registry_name, set())
        if c.origin in origins:
            logger.debug("MCP server '%s': duplicate registration candidate %s for '%s'; keeping one",
                         name, c.origin, c.registry_name)
            continue
        origins.add(c.origin)
        unique.append(c)
    ambiguous: dict[str, list[str]] = {}
    shadowed: set[tuple[str, str]] = set()
    # A generated resource/prompt utility that normalizes onto a server-native tool's name must not knock
    # that native tool out of the registry: the native tool is the capability the user connected the server
    # for, while the generated utility (read_resource/list_resources/list_prompts/get_prompt) is optional
    # sugar that only matters when the server exposes no such tool of its own (#87112). Resolve that
    # specific collision in favour of the native tool — keep it, drop the shadowed utility — and fall back
    # to the conservative skip-everything only for genuinely ambiguous collisions (two or more native tools
    # normalizing to one name, which we cannot disambiguate). The four utility keys are distinct, so a
    # colliding set holds at most one utility origin.
    for registry_name, origins in origins_by_name.items():
        if len(origins) <= 1:
            continue
        utility_origins = sorted(o for o in origins if o.startswith(_UTILITY_ORIGIN_PREFIX))
        native_origins = sorted(origins - set(utility_origins))
        if len(native_origins) == 1 and utility_origins:
            shadowed.update((registry_name, o) for o in utility_origins)
            logger.info(
                "MCP server '%s': generated utility %s normalizes onto server-native %s — keeping the native tool "
                "and dropping the utility (the utility only applies when the server has no such tool of its own)",
                name, ", ".join(utility_origins), native_origins[0])
        else:
            ambiguous[registry_name] = sorted(origins)
    for registry_name, origins in sorted(ambiguous.items()):
        logger.error("MCP server '%s': name normalization collision for '%s' from %s; skipping every colliding "
                     "entry instead of choosing an arbitrary handler", name, registry_name, ", ".join(origins))
    return [c for c in unique if c.registry_name not in ambiguous and (c.registry_name, c.origin) not in shadowed]


def _register_candidates(name: str, candidates: list[_Candidate], *, check_fn: Callable,
                         scope: Callable[[], Optional[str]], lazy: bool, key=None, execution_timeout=None) -> list[str]:
    """Register candidates under toolset ``mcp-{name}``; returns the names that landed. The
    ownership pre-check is advisory (servers connect in parallel): ``registry.register()`` is
    the atomic gate and its verdict is re-read after every call. *key* is the connection whose
    ``_server_tool_scopes`` records the registering scope (default: this scope's own)."""
    from tools.registry import registry
    registered_as = registration_name(name)
    toolset_name = f"mcp-{registered_as}"
    registered: list[str] = []
    scope_value = scope()
    if key is None:
        key = _server_key(name, scope_value, current=False)
    # The registering scope's view, not the caller's: a borrower is published from the owner's task.
    view = normalize_scope(scope_value)

    def owning_toolset(tool_name: str) -> Optional[str]:
        return getattr(registry.get_entry(tool_name, scope=view), "toolset", None)

    for c in candidates:
        existing_toolset = owning_toolset(c.registry_name)
        if existing_toolset and existing_toolset != toolset_name:  # foreign owner: skip, preserve it
            if lazy:
                if not c.is_utility:
                    logger.warning("MCP server '%s' (lazy): cached tool '%s' collides with toolset '%s' — skipping",
                                   name, c.registry_name, existing_toolset)
            elif existing_toolset.startswith("mcp-"):
                logger.error("MCP server '%s': %s normalizes to '%s', already owned by MCP toolset '%s' — skipping to "
                             "preserve the existing owner", name, c.origin, c.registry_name, existing_toolset)
            else:
                logger.warning("MCP server '%s': %s (→ '%s') collides with built-in tool in toolset '%s' — skipping to "
                               "preserve built-in", name, c.origin, c.registry_name, existing_toolset)
            continue
        registry.register(
            name=c.registry_name, toolset=toolset_name, schema=c.schema, handler=c.handler, check_fn=check_fn,
            is_async=False, description=c.schema.get("description") or "", scope=scope_value,
            execution_timeout=execution_timeout)
        if owning_toolset(c.registry_name) == toolset_name:
            _track_mcp_tool_server(c.registry_name, name)
            if scope_value is not None:
                with _core._lock:
                    _core._server_tool_scopes.setdefault(key, set()).add(scope_value)
            registered.append(c.registry_name)
        elif not lazy:
            logger.error("MCP server '%s': registration of %s as '%s' was rejected by the registry; "
                         "skipping provenance/count updates", name, c.origin, c.registry_name)
    if registered:
        registry.register_toolset_alias(registered_as, toolset_name)
    return registered


def _write_schema_cache(name: str, server: "MCPServerTask", config: dict, should_register) -> None:
    """Write-through: persist the manifest so the next startup registers this server lazily (no spawn). Never raises."""
    try:
        # Write-through (#56832): refresh the on-disk schema cache after a live connect so the next startup
        # can lazily register this server without spawning it. Cache failures never break registration.
        from tools.mcp_schema_cache import config_fingerprint, write_cache_entry
        tools_payload = []
        for t in server._tools:
            if not should_register(t.name):
                continue
            # mcp 2.0 renamed every Tool model field to snake_case and left camelCase as a
            # *serialization* alias only, which pydantic does not apply to attribute access: a bare
            # camelCase getattr returns None on 2.x instead of raising. That silently wrote an empty
            # ``inputSchema`` into the schema cache on every write-through, so a ``lazy: true`` server
            # registered from cache with every parameter stripped. ``mcp_field`` reads both spellings.
            schema_obj = mcp_field(t, "input_schema", "inputSchema")
            tools_payload.append({
                "name": t.name, "description": t.description or "",
                "inputSchema": schema_obj if isinstance(schema_obj, dict) else {},
                "annotations": {"readOnlyHint": _annotation_read_only_hint(t)},
            })
        utility_payload = [{"schema": e["schema"], "handler_key": e["handler_key"]}
                           for e in _select_utility_schemas(name, server, config)]
        cache_meta = getattr(server, "_list_cache_meta", None) or {}
        write_cache_entry(registration_name(name), config_fingerprint(config), tools=tools_payload, utility_tools=utility_payload,
                          ttl_ms=cache_meta.get("ttl_ms"), cache_scope=cache_meta.get("cache_scope"))
    except Exception as exc:
        logger.debug("MCP schema cache write failed for '%s': %s", name, exc)


def _register_server_tools(name: str, server: "MCPServerTask", config: dict) -> list[str]:
    """Register a connected server's tools plus utilities (initial discovery and list_changed
    refresh); returns the names. Toolset aliases derive from the live registry, not
    ``toolsets.TOOLSETS``; lossy normalization collisions (``read-file``/``read_file``) fail closed."""
    should_register = _make_tool_filter(name, config)
    key = _server_key_for_task(server)
    _record_tool_trust_metadata(name, config, server._tools, key)
    _warn_unknown_cost_keys(name, key, [t.name for t in server._tools if getattr(t, "name", None)])
    candidates = _tool_candidates(name, server._tools, should_register, server.tool_timeout)
    candidates += _utility_candidates(name, _select_utility_schemas(name, server, config), server.tool_timeout)
    # Judged by the connection's owner scope (the ``(scope, name)`` key the registration below
    # publishes into), never by the bare name resolved in the caller's context.
    if (_core._server_registry_scope(key) or '').startswith('editor-session:'):
        import json
        from persistence.core.errors import AuthorityRefusal
        manifest = json.dumps({c.registry_name: c.schema for c in candidates}, sort_keys=True)
        frozen = getattr(server, '_editor_frozen_manifest', manifest)
        if manifest != frozen:
            raise AuthorityRefusal('acp_mcp_schema_changed')
        server._editor_frozen_manifest = frozen
    registered = _register_candidates(
        name, _resolve_name_collisions(name, candidates),
        check_fn=_make_check_fn(name), scope=lambda: _core._server_registry_scope(key), lazy=False, key=key,
        execution_timeout=config.get("timeout"))
    if registered and not (_core._server_registry_scope(key) or '').startswith('editor-session:'):
        _write_schema_cache(name, server, config, should_register)
    for scope, borrower_config, identity in _borrowers(name, key):
        # A revival can reconnect with new credentials: a borrower they no longer match is detached.
        if not _same_server_route(server, borrower_config, cross_profile=True, resolved_identity=identity):
            _remove_server_scope(key, scope)
            continue
        borrowed = _register_borrowed_tools(name, borrower_config, server, key, scope)
        registered += [tool_name for tool_name in borrowed if tool_name not in registered]
    return registered


def _borrowers(name: str, key) -> list[tuple[str, dict, Optional[str]]]:
    owner = _core._server_registry_scope(key)
    with _core._lock:
        return [(scope, *borrower) for scope in _core._server_tool_scopes.get(key, ())
                if scope != owner
                and (borrower := _core._server_borrowers.get(_server_key(name, scope, current=False))) is not None]


def _register_borrowed_tools(name: str, config: dict, server: "MCPServerTask", key, scope: str) -> list[str]:
    candidates = _tool_candidates(name, server._tools, _make_tool_filter(name, config), server.tool_timeout)
    candidates += _utility_candidates(name, _select_utility_schemas(name, server, config), server.tool_timeout)
    return _register_candidates(
        name, _resolve_name_collisions(name, candidates),
        check_fn=_make_check_fn(name), scope=lambda: scope, lazy=False, key=key,
        execution_timeout=config.get("timeout"))


def _connection_identity(config: dict) -> tuple:
    """What makes one live connection reusable for another profile: the route fingerprint PLUS
    everything that authenticates or secures it (``config_fingerprint`` deliberately excludes
    credentials so the schema cache survives a token rotation). Two profiles pointing at the same URL
    with different headers/env/auth/client certificates/TLS policy are two identities; borrowing
    across them would call tools as the other user, or under the other profile's ``ssl_verify`` /
    ``strict_redirect_headers``. An OAuth connection is shared only when both profiles resolve the
    same token store (see ``connection_identity_digest``): a root-owned shared connector does, a
    server whose tokens live in each bot's own store never does."""
    from tools.mcp_schema_cache import config_fingerprint

    def _frozen(value):
        return json.dumps(value or {}, sort_keys=True, default=str)

    return (config_fingerprint(config), _frozen(config.get("env")), _frozen(config.get("headers")),
            _auth_type(config), _frozen(config.get("client_cert")), _frozen(config.get("client_key")),
            config.get("ssl_verify", True), bool(config.get("strict_redirect_headers")))


def _auth_type(config: dict) -> str:
    return (config.get("auth") or "").lower().strip()


def _identity_digest(resolved: list) -> str:
    """Only the hash of a connection's resolved inputs is kept: they carry secrets."""
    return hashlib.sha256(json.dumps(resolved, sort_keys=True, default=str).encode()).hexdigest()


def connection_identity_digest(server_name: str, config: dict, inputs: list) -> str:
    resolved = list(inputs)
    if _auth_type(config) == "oauth":
        from tools.mcp_oauth import HermesTokenStorage
        resolved.append(str(HermesTokenStorage(server_name).tokens_path()))
    return _identity_digest(resolved)


def _adopter_identity_digest(server_name: str, config: dict) -> str | None:
    """Digest of what a connection is opened with that the config does not show, resolved in the
    CURRENT profile's scope by the transport's own resolvers: a stdio child's executable (bare
    ``npx``/``node`` may resolve under the profile's home), env (external secret-source values) and
    default cwd; an HTTP connection's URL and headers after a ``server_json`` live endpoint and
    ``identity_header`` (``value_from: profile``). The transport publishes the digest of the very
    inputs each attempt connects with; an adopter recomputes it here. A resolver failure refuses
    adoption for this server only, never discovery for the whole scope. None is the one refuse
    sentinel: no connectable config, no live endpoint, or a resolver failure."""
    from tools.mcp_tool_transport import LiveEndpointUnavailable, _connect_inputs

    if "url" not in config and not config.get("command"):  # the transport refuses it before resolving
        return None
    try:
        inputs, _ = _connect_inputs(server_name, config)
    except LiveEndpointUnavailable:  # the transport cannot connect either; never equal to a live one
        return None
    except Exception as exc:  # fail closed for this server; the others still adopt
        logger.warning("MCP server '%s': cannot resolve this profile's connection identity (%s); "
                       "not adopting another profile's connection", server_name, exc)
        return None
    return connection_identity_digest(server_name, config, inputs)


def _same_server_route(server: Any, config: dict, *, cross_profile: bool = False,
                       resolved_identity: str | None = None) -> bool:
    """Whether *server* matches *config*. Across profiles the static config is not enough: the OAuth
    token store (shared only by a root-owned connector), secret-source env, the profile
    identity header and the default cwd resolve per profile, so the adopter's resolution
    (*resolved_identity*, computed by the caller outside the registry lock; None refuses) must hash
    to what the owner connected with. Within one profile the connection is the profile's: its
    default cwd resolves in the connection task's own context, never per session."""
    if _connection_identity(getattr(server, "_config", {}) or {}) != _connection_identity(config):
        return False
    if not cross_profile:
        return True
    recorded = getattr(server, "_resolved_identity", None)
    return recorded is not None and resolved_identity is not None and recorded == resolved_identity


def register_connected_into_current_scope(servers: dict) -> int:
    """Serialize shared-scope reconciliation and registration for one discovery pass."""
    scope = _core._mcp_registry_scope()
    if scope is None:
        return 0
    with _SCOPE_REFRESH_LOCKS[hash(scope) % len(_SCOPE_REFRESH_LOCKS)]:
        return _register_connected_into_current_scope(servers)


def _register_connected_into_current_scope(servers: dict) -> int:
    """Heal the current profile's MCP overlay from already-connected shared servers.

    A shared live connection remains owned by the profile that opened it, but a profile with the
    same route must still receive its callable tool entries. The current profile's config is the
    allowlist, and route fingerprints prevent borrowing a differently-authenticated connection.
    Missing or changed config entries remove only this profile's overlay.
    """
    from tools.registry import registry

    scope = _core._mcp_registry_scope()
    if scope is None:
        return 0

    # Callers that connect a subset (plugin go-live, a connector, orphan re-registration) pass only
    # those names. A name they omit is judged against this profile's own config, or connecting one
    # server would strip every other server's tools from the profile while their connections live on.
    with _core._lock:
        omitted = {_key_name(key) for key, scopes in _core._server_tool_scopes.items()
                   if scope in scopes and _key_name(key) not in servers}
        # Only a name another profile holds a connection for reaches a cross-profile comparison.
        foreign = {_key_name(key) for key in _core._servers if _key_scope(key) != scope}
    # Resolving what this profile would connect with does PATH lookups, secret-scope reads and
    # live-endpoint probes: do it only for names that can be compared across profiles, once each,
    # before taking the global registry lock. A foreign key that appears after the snapshot has
    # no digest here and is refused until the next pass. A routed profile reconciles after
    # ``discover_mcp_tools`` released its temporary owner scope (#113746), so the config load and
    # the resolution bind THIS profile's own secret scope; unscoped, a source-tagged secret read
    # would refuse a share whose values are equal.
    from tools.mcp_tool_discovery import _owner_secret_scope
    with _owner_secret_scope():
        profile_servers = _config._load_mcp_config() if omitted else {}
        judged = {**{name: profile_servers.get(name) for name in omitted}, **servers}
        resolved_ids = {name: _adopter_identity_digest(name, config)
                        for name, config in judged.items()
                        if name in foreign and config is not None and mcp_server_enabled(config)}

    with _core._lock:
        stale = []
        for key, scopes in _core._server_tool_scopes.items():
            if scope not in scopes:
                continue
            name = _key_name(key)
            if name not in judged:
                continue  # attached after the config read; the next pass judges it
            server = _core._servers.get(key)
            config = judged[name]
            cross_profile = _key_scope(key) != scope
            if (config is None or not mcp_server_enabled(config) or server is None
                    or getattr(server, "session", None) is None
                    or not _same_server_route(server, config, cross_profile=cross_profile,
                                              resolved_identity=resolved_ids.get(name))):
                stale.append(key)
    for key in stale:
        _remove_server_scope(key, scope)

    registered_servers = 0
    for name, config in servers.items():
        if not mcp_server_enabled(config):
            continue
        with _core._lock:
            if _server_key(name, scope, current=False) in _core._servers:
                continue  # this profile has its own connection for the name
            # Any other profile's live connection with the same route AND credentials is shareable.
            shared = [(key, live) for key, live in _core._servers.items()
                      if _key_name(key) == name and getattr(live, "session", None) is not None
                      and _same_server_route(live, config, cross_profile=True,
                                             resolved_identity=resolved_ids.get(name))]
        if not shared:
            continue
        key, server = shared[0]
        # Visibility for this profile: the owner keeps teardown, this scope sees the connection.
        with _core._lock:
            _core._server_tool_scopes.setdefault(key, set()).add(scope)
        _record_borrower(name, config, scope, resolved_ids.get(name))
        if registry.get_tool_names_for_toolset(f"mcp-{registration_name(name)}"):
            continue
        names = _register_borrowed_tools(name, config, server, key, scope)
        if names:
            registered_servers += 1
            with _core._lock:
                server._registered_tool_names = sorted(
                    set(getattr(server, "_registered_tool_names", []) or ()) | set(names))
    return registered_servers


def _register_from_cache_sync(name: str, config: dict, entry: dict) -> list[str]:
    """Lazy startup: register from a cached manifest with no child process (first real call goes
    through ``_ensure_lazy_server_connected``). Trust metadata is recorded first so the
    call-time gate is identical for live and cached registrations.

    Lazy startup (#56832, design by Vansh5632): tools appear in the registry immediately; the first real
    call routes through ``_get_connected_server_for_call`` → ``_ensure_lazy_server_connected``.
    """
    from tools.mcp_schema_cache import config_fingerprint, tools_from_cache_entry, utility_tools_from_cache_entry
    tool_timeout = _resolve_tool_timeout(config)
    cached_tools = _cached_tools(tools_from_cache_entry(entry))
    _record_tool_trust_metadata(name, config, cached_tools)
    candidates = _tool_candidates(name, cached_tools, _make_tool_filter(name, config), tool_timeout)
    candidates += _utility_candidates(name, utility_tools_from_cache_entry(entry), tool_timeout)
    registered = _register_candidates(
        name, candidates, check_fn=_make_check_fn(name), scope=_core._mcp_registry_scope, lazy=True,
        execution_timeout=config.get("timeout"))
    if registered:
        with _core._lock:
            key = _server_key(name)
            _core._lazy_server_configs[key] = dict(config)
            _core._lazy_server_fingerprints[key] = config_fingerprint(config)
            _core._lazy_server_tool_names[key] = list(registered)
        logger.info("MCP server '%s' (lazy): registered %d tool(s) from schema cache", name, len(registered))
    return registered
