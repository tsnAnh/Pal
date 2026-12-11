"""A bot that owns no Discord token posts through the running gateway's shared Discord adapter: ``hermes send``, the
send_message tool and cron delivery all end in :func:`send`. The adapter posts with the gateway's own client, so the
bot's identity is whatever the adapter uses for replies in that channel, and the token never leaves the gateway."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Callable, Optional

from agent.secret_scope import get_secret
from gateway.config import Platform, PlatformConfig
from gateway.outbound.senders import (
    SharedBotTargetRefused, _dispatch_on_gateway_loop, _live_adapter, _sanitize_error_text)

logger = logging.getLogger("tools.send_message_tool")

VERB = "discord-send"
NO_GATEWAY = ("No running gateway answered. A bot without its own Discord token sends through the gateway's shared "
              "bot: start it with `hermes gateway start` and try again.")
_SEND_ATTEMPTS = 3
_RETRY_DELAY_S = 1.0
_GATEWAY_WAIT_S = 60.0
_CLIENT_WAIT_S = _GATEWAY_WAIT_S + 15.0
_MAX_ERROR_CHARS = 300


def holds_no_token(pconfig: Any) -> bool:
    return not ((getattr(pconfig, "token", None) or "").strip() or (get_secret("DISCORD_BOT_TOKEN", "") or "").strip())


def routed_here() -> bool:
    from cron.scheduler_preflight import _primary_profile_routes_for_current_home
    return any(str(route.platform).lower() == "discord" for route in _primary_profile_routes_for_current_home())


def config_for(pconfig: Optional[PlatformConfig]) -> PlatformConfig:
    return pconfig if pconfig is not None and pconfig.enabled else PlatformConfig(enabled=True)


def _failure(detail: Any) -> dict:
    return {"error": _sanitize_error_text(str(detail or "send failed"))[:_MAX_ERROR_CHARS]}


async def deliver(runner: Any, profile: str, chat_id: str, thread_id: Optional[str], text: str) -> dict:
    """Runs on the gateway loop: the route gate, then one send through the shared adapter."""
    platform = Platform.DISCORD
    if not runner._is_shared_bot_satellite(profile, platform):
        return _failure(f"Profile '{profile}' has no Discord channels routed through the shared bot, so it cannot "
                        "send to Discord.")
    if not runner._shared_bot_target_allowed(platform, profile, chat_id, thread_id):
        return _failure(f"Profile '{profile}' shares the default profile's bot and no gateway.profile_routes entry "
                        f"routes discord:{chat_id}" + (f" thread {thread_id}" if thread_id else "")
                        + " to it; refusing to send through the shared bot.")
    adapter = runner._authorization_adapter(platform, profile)
    if adapter is None:
        return _failure("The gateway's Discord bot is not connected.")
    metadata = {"thread_id": thread_id} if thread_id else None
    for attempt in range(1, _SEND_ATTEMPTS + 1):
        result = await adapter.send(chat_id=chat_id, content=text, metadata=metadata)
        if result.success:
            return {"success": True, "message_id": result.message_id}
        if not getattr(result, "retryable", False) or attempt == _SEND_ATTEMPTS:
            logger.error("discord send for profile %s to %s failed (attempt %d)", profile, chat_id, attempt)
            return _failure(f"Discord send failed: {result.error}")
        logger.warning("discord send for profile %s to %s failed (attempt %d); retrying", profile, chat_id, attempt)
        await asyncio.sleep(_RETRY_DELAY_S * attempt)
    raise AssertionError("unreachable")


def _ask_gateway(profile: str, chat_id: str, thread_id: Optional[str], text: str) -> dict:
    from gateway.control_socket import query_gateway_control
    from hermes_constants import get_default_hermes_root
    params = {"profile": profile, "chat_id": chat_id, "text": text, **({"thread_id": thread_id} if thread_id else {})}
    answer = query_gateway_control(get_default_hermes_root(), VERB, params=params, timeout=_CLIENT_WAIT_S)
    return answer if answer is not None else {"error": NO_GATEWAY}


async def send(chat_id: str, text: str, *, thread_id: Optional[str] = None) -> dict:
    """One message (already within Discord's length limit) to a channel routed to the active profile."""
    from hermes_cli.profiles import get_active_profile_name
    profile = get_active_profile_name()
    try:
        runner, _ = _live_adapter(Platform.DISCORD, chat_id, thread_id)
    except SharedBotTargetRefused as exc:
        return _failure(exc)
    if runner is not None:
        result = await _dispatch_on_gateway_loop(
            runner, lambda: deliver(runner, profile, chat_id, thread_id, text), "discord shared send: failed to schedule")
    else:
        result = await asyncio.to_thread(_ask_gateway, profile, chat_id, thread_id, text)
    return {**result, "platform": "discord", "chat_id": chat_id} if result.get("success") else result


def send_verb(runner: Any, loop: asyncio.AbstractEventLoop) -> Callable[[dict, str], dict]:
    """Control-socket handler (same-user peer only). A reply of ``{"error"}`` is the answer, never an exception."""

    def _handler(params: dict, _peer: str) -> dict:
        profile, chat_id, thread_id, text = (params.get(key) for key in ("profile", "chat_id", "thread_id", "text"))
        if not (isinstance(profile, str) and profile and isinstance(chat_id, str) and chat_id.isdigit()
                and (thread_id is None or (isinstance(thread_id, str) and thread_id.isdigit()))
                and isinstance(text, str) and text.strip()):
            return _failure("invalid discord send request")
        future = asyncio.run_coroutine_threadsafe(deliver(runner, profile, chat_id, thread_id, text), loop)
        try:
            return future.result(timeout=_GATEWAY_WAIT_S)
        except TimeoutError:
            return {**_failure("The Discord send timed out and may still have been delivered."), "delivery": "uncertain"}
        except Exception:
            logger.exception("discord send for profile %s failed", profile)
            return _failure("Discord send failed.")

    return _handler
