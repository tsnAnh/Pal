"""Wire contracts (see ``base.py``). Importing this package fills the registry tables; every topic
module is listed here so the generator and the runtime see the same catalog."""

from . import (
    asr,
    billing_delegation,
    bot_keys,
    bot_settings,
    bot_teach,
    capabilities,
    chat_channels,
    chat_provider,
    claude_login,
    common,
    config_free_tier_control,
    connectors,
    connectors_operation,
    decisions,
    diag,
    display,
    events,
    gateway_service,
    github_token,
    google_workspace,
    guards,
    host_kit,
    webhook_routes,
    groups_bot_relay,
    host,
    host_update,
    i18n,
    liveness,
    library,
    machine,
    model_providers,
    profile_templates,
    profiles_vault_complete_foreign_subagents,
    projects,
    public_url,
    prompt,
    server_requests,
    sessions,
    speech_memory,
    tools_commands,
    tools_mcp_plugins,
    account,
    workspace,
)
from . import canonical, canonical_bot_threads, canonical_bridge, canonical_auth, canonical_connector_access, canonical_device, canonical_devices, canonical_forms, canonical_kanban, canonical_mcp_actions, canonical_reach, canonical_search
from .base import JsonValue, Params, Payload, Result, WireEnum
from .registry import CANONICAL_METHODS, CANONICAL_NAMESPACES, EVENTS, METHODS, SERVER_REQUESTS

__all__ = ["CANONICAL_METHODS", "CANONICAL_NAMESPACES", "EVENTS", "METHODS", "SERVER_REQUESTS", "JsonValue", "Params", "Payload", "Result", "WireEnum"]
