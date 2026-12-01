from __future__ import annotations

import asyncio
import contextlib
import logging
from pathlib import Path

from agent.i18n import t
from gateway import push_health, push_notify
from gateway.device_registry import PushConfigError

logger = logging.getLogger(__name__)


def install_push_health_notices(runner, loop: asyncio.AbstractEventLoop) -> None:
    def on_loop(profile_home: str, error: PushConfigError) -> None:
        task = loop.create_task(send_push_health_notice(runner, profile_home, error))
        task.add_done_callback(_log_notice_failure)

    def on_error(authority, error: PushConfigError) -> None:
        loop.call_soon_threadsafe(on_loop, str(authority.profile_id), error)

    push_notify.set_health_listener(on_error)


def _home_key(home) -> Path:
    return Path(str(home)).resolve()


def _log_notice_failure(done: asyncio.Future) -> None:
    try:
        done.result()
    except asyncio.CancelledError:
        return
    except Exception:
        logger.warning("Push configuration notice failed", exc_info=True)


async def send_push_health_notice(runner, profile_home: str, error: PushConfigError) -> None:
    from gateway.run import _async_profile_runtime_scope
    from gateway.warning_notifications import present_notification
    from hermes_constants import get_routing_process_hermes_home

    explanation = push_health.explain(error)
    served_homes = runner._served_profile_homes or {}
    owner = _home_key(profile_home)
    logger.warning("Broadcasting push configuration notice: %s", explanation.problem)
    for profile, platform, _cfg, home, transport in list(runner._served_home_channel_transports()):
        served_home = served_homes.get(profile) if profile is not None else None
        if _home_key(served_home or get_routing_process_hermes_home()) != owner:
            continue
        scope = _async_profile_runtime_scope(Path(served_home)) if served_home else contextlib.nullcontext()
        async with scope:
            message = t("gateway.push_health.config_error", problem=explanation.problem, fix=explanation.fix)
            await present_notification(
                lambda: runner._send_home_channel_message(
                    platform, home, transport, message, "Push configuration notice failed for %s:%s: %s"),
                platform=platform)
