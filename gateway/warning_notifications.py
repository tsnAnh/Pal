"""Delivery policy for engine diagnostics, never assistant or command responses."""

from agent.i18n import t
from gateway.audience.model import Audience
from gateway.display_config import resolve_display_setting, status_notices_enabled, with_display_overrides


class DiagnosticText(str):
    """Producer-owned classification on the legacy two-argument status callback.

    String behavior and event kind stay unchanged for existing plugin renderers.
    Durable carriers must serialize their own category, not this in-memory marker.
    """


class TerminalFailureText(DiagnosticText):
    """The turn-ending provider failure status: the failed turn's final reply repeats it, so chat
    surfaces drop this copy whatever its length or shape (#72131)."""


LOCAL_CONSOLE = object()
_pal_egress_types: tuple[type, ...] = ()


def register_pal_egress(adapter_type: type) -> type:
    """Declare *adapter_type* the Pal app's own canonical-stream adapter (``LocalSessionAdapter``)."""
    global _pal_egress_types
    _pal_egress_types += (adapter_type,)
    return adapter_type


def is_pal_egress(adapter) -> bool:
    """The Pal app's own adapter is the only chat destination that may carry a diagnostic.

    Trust is the adapter's type: never a platform string, relay metadata, API input or a flag a
    caller supplies. ``None`` (no adapter found) is an unknown destination and fails closed.
    """
    return isinstance(adapter, _pal_egress_types)


def diagnostic_egress_blocked(adapter) -> bool:
    """True when a diagnostic bound for *adapter* must not leave the gateway, whatever the display
    config says. ``LOCAL_CONSOLE`` marks an in-process operator console that is no chat egress."""
    return adapter is not LOCAL_CONSOLE and not is_pal_egress(adapter)


def is_warning_status(event_type: str, message: str) -> bool:
    return event_type == "warn" or isinstance(message, DiagnosticText)


def is_diagnostic_notice(notice) -> bool:
    """Out-of-band ``AgentNotice`` classification shared by the gateway, TUI and CLI sinks.

    Credit-service notices are automatic diagnostics at every level (usage bands are ``info``,
    ``credits.restored`` is ``success``); everything else is diagnostic only when it warns.
    """
    return (getattr(notice, "level", None) in {"warn", "error"}
            or str(getattr(notice, "key", "") or "").startswith("credits."))


def diagnostic_metadata(event) -> dict:
    """``{"notification_category": "diagnostic"}`` for a trusted diagnostic-only wake, else ``{}``.

    Only internal wakes may classify a turn; human content never does.
    """
    if getattr(event, "internal", False) and (getattr(event, "metadata", None) or {}).get(
            "notification_category") == "diagnostic":
        return {"notification_category": "diagnostic"}
    return {}


def effective_user_config() -> dict:
    """The active profile's effective config, or ``{}`` when it cannot be read (presentation fails open)."""
    from hermes_cli.config_effective import load_user_config_effective
    try:
        config = load_user_config_effective()
    except Exception:
        return {}
    return config if isinstance(config, dict) else {}


def status_notices_visible(platform, overrides=None) -> bool:
    user_config = with_display_overrides(effective_user_config(), platform, overrides or {})
    return status_notices_enabled(user_config, platform)


def diagnostic_turn_muted(display_metadata, platform, user_config=None, *, adapter=LOCAL_CONSOLE) -> bool:
    """One admission rule for every surface: a diagnostic-category wake mutes its turn's
    presentation when the destination is not the Pal app or the owning policy hides diagnostics.
    Human content never mutes."""
    return ((display_metadata or {}).get("notification_category") == "diagnostic"
            and (diagnostic_egress_blocked(adapter) or not warning_notifications_enabled(platform, user_config)))


def diagnostic_wake_muted(event, user_config=None, *, adapter=LOCAL_CONSOLE) -> bool:
    """Only trusted diagnostic-only wakes can mute a turn, never human content."""
    snapshot = getattr(event, "_notification_reply_muted", None)
    if isinstance(snapshot, bool):
        return snapshot
    return bool(getattr(event, "internal", False)) and diagnostic_turn_muted(
        getattr(event, "metadata", None), event.source.platform, user_config, adapter=adapter)


def turn_error_text(source) -> str:
    return t("gateway.errors.member_failed" if getattr(source, "audience", None) is Audience.MEMBER else "gateway.errors.generic_failed")


def render_notification(render, *, platform, diagnostic=True, user_config=None, adapter=LOCAL_CONSOLE) -> bool:
    """Invoke a synchronous UI renderer only when its classified content is visible.

    Return whether the renderer ran, not whether a transport delivered anything.
    Call only at a presentation sink, never around producer callbacks or persistence.
    The caller supplies the owning scope/turn snapshot; exceptions remain its policy. A renderer
    that delivers to a chat passes its ``adapter``: a diagnostic only renders for the Pal app.
    """
    if diagnostic and (diagnostic_egress_blocked(adapter) or not warning_notifications_enabled(platform, user_config)):
        return False
    render()
    return True


async def present_notification(present, *, platform, diagnostic=True, user_config=None, adapter=None) -> bool:
    """Async twin of :func:`render_notification` for lifecycle emitters that await a send.

    Return whether the presenter ran; its own receipt/exception is the caller's to interpret.
    The caller binds the owning profile scope BEFORE calling (watchers/shutdown fan-outs).
    Every awaited send goes to a chat adapter, so a diagnostic runs only for the Pal app's own
    adapter; the default ``adapter=None`` is an unknown destination and stays silent.
    """
    if diagnostic and (diagnostic_egress_blocked(adapter) or not warning_notifications_enabled(platform, user_config)):
        return False
    await present()
    return True


def warning_notifications_enabled(platform, user_config=None) -> bool:
    """Use the turn snapshot when supplied, otherwise the active profile's effective config.

    No surface exemption: direct command/API outcomes are not notifications.
    Unknown values never opt in; null inherits via the canonical display resolver.
    """
    if user_config is None:
        user_config = effective_user_config()
    elif not isinstance(user_config, dict):
        user_config = {}
    platform_key = getattr(platform, "value", platform)
    return not resolve_display_setting(user_config, platform_key, "suppress_warning_notifications", False)
