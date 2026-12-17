"""Restart-completion notices for GatewayRunner: the requester's "restarted" reply and its replay.

Split out of ``gateway/run_notifications.py``; ``GatewayNotificationsMixin`` inherits it, so these
stay bound onto ``GatewayRunner`` through the MRO. ``gateway.run`` internals are imported lazily
inside method bodies (import cycle), so ``patch("gateway.run.X")`` keeps intercepting them.

A notice that could not be sent yet is kept, never consumed (#66589). Telegram refuses sends with
``send_path_degraded`` until its first getUpdates of the polling generation succeeds, and a platform
can still be down when the boot pass runs. The ``.restart_notify.json`` marker used to be unlinked
in ``finally`` either way, so the /restart confirmation was lost. Both markers (this one and the
planned-restart ``.restart_pending.json``) are now replayed when the platform reconnects and when an
adapter's send path heals in place (``_schedule_restart_notice_replay``). A kept requester marker
expires after ``_RESTART_NOTICE_TTL_SECONDS``, so a chat whose platform never comes back cannot leave
it behind for good (it also arms the redelivered-/restart guard of the next boot).
"""

from __future__ import annotations

import asyncio
import contextvars
import json
import logging
import time
from typing import Optional

from agent.i18n import t
from gateway.chat_bot_identity import installed_bot_name
from gateway.config import Platform
from gateway.restart_notice import restart_notice_enabled
from gateway.run_shutdown import _delivery_target_key, _notice_target_key, _send_error, _send_failed
from hermes_cli.profiles import get_profile_dir
from hermes_constants import get_process_hermes_home

logger = logging.getLogger("gateway.run")

# Long enough for a slow drain plus a platform's reconnect ladder; short enough that a requester
# whose platform never comes back is not answered hours later.
_RESTART_NOTICE_TTL_SECONDS = 30 * 60


def _notice_expired(path) -> bool:
    try:
        return time.time() - path.stat().st_mtime > _RESTART_NOTICE_TTL_SECONDS
    except OSError:
        return True


def _served_notice_target_key(profile: Optional[str], platform_value: str, chat_id, thread_id) -> tuple:
    """Notice-dedupe key for one SERVED profile's home channel.

    A secondary uses the ``<profile>:<platform>`` key convention the runtime status already
    stamps in ``gateway_state.json``; the launch profile keeps the bare platform value so a
    marker written before this change still matches its delivered targets.
    """
    return _notice_target_key(
        platform_value if profile is None else f"{profile}:{platform_value}", chat_id, thread_id)


def _startup_online_message(profile: Optional[str]) -> str:
    home = get_process_hermes_home() if profile is None else get_profile_dir(profile)  # profile None = launch profile
    name = installed_bot_name(home)
    return t("gateway.startup.online") if name is None else t("gateway.startup.online_named", name=name)


def _safe_delivery_transport(platform, config, adapters, *, profile: Optional[str] = None):
    """``resolve_delivery_transport`` isolated to one target: ``None`` (logged) on failure.

    The fan-out spans every served profile, so one profile's broken adapter must not abort the
    pass and starve every profile after it in dict order.
    """
    from gateway.delivery import resolve_delivery_transport
    try:
        return resolve_delivery_transport(platform, config, adapters)
    except Exception as exc:
        logger.debug(
            "Home-channel transport unavailable for %s%s: %s",
            f"{profile}:" if profile else "", getattr(platform, "value", platform), exc)
        return None

# Storage causes that clear on their own (one session's lease/compression, not the store): the
# home-channel notice appends the operator restart tail for every OTHER cause.
_SELF_CLEARING_STORAGE_CAUSES = frozenset({"compression", "compression_closed", "turn_lease"})


class GatewayRestartNoticeMixin:
    """``_send_restart_notification`` and the replay that retries it (and the planned-restart notice)."""

    _restart_notice_lock: Optional[asyncio.Lock] = None
    _restart_notice_context: Optional[contextvars.Context] = None
    _restart_notice_claimed: Optional[str] = None  # the requester marker the boot pass read

    def _note_restart_notice_boot(self) -> None:
        """The boot pass reached a restart notice: from here on, replays may run, in this context."""
        if self._restart_notice_context is None:
            self._restart_notice_context = contextvars.copy_context()

    async def _send_restart_notification(self, *, replay: bool = False) -> Optional[tuple[str, str, Optional[str]]]:
        """Notify the chat that initiated /restart that the gateway is back.

        The marker is consumed when the notice is delivered, suppressed, or provably undeliverable.
        It is kept while the requester's platform has no live transport or refuses the send because its
        send path is not ready (Telegram's ``send_path_degraded`` before its first getUpdates),
        so the reconnect / send-path-healed replay can deliver it. One lock serializes the boot pass
        against a replay, so the notice cannot go out twice. A ``replay`` only answers the marker the
        boot pass read: a newer one belongs to a /restart this process has not performed yet."""
        from gateway.run import _hermes_home
        if self._restart_notice_lock is None:
            self._restart_notice_lock = asyncio.Lock()
        if not replay:
            self._note_restart_notice_boot()
        async with self._restart_notice_lock:
            notify_path = _hermes_home / ".restart_notify.json"
            if not notify_path.exists():
                return None
            keep = True  # a send cancelled mid-flight (shutdown) is not proof of delivery: keep it
            try:
                raw = notify_path.read_text(encoding="utf-8-sig")
                if not replay:
                    self._restart_notice_claimed = raw
                elif raw != self._restart_notice_claimed:
                    return None  # the next /restart's marker: not ours to answer or consume
                if _notice_expired(notify_path):
                    logger.warning("Restart notification dropped: still undelivered after %d minutes",
                                   _RESTART_NOTICE_TTL_SECONDS // 60)
                    keep = False
                    return None
                target, keep = await self._deliver_restart_notification(json.loads(raw))
                return target
            except Exception:  # health: allow BLE001 -- moved boundary: a failed notice never breaks the boot pass
                keep = False
                logger.warning("Restart notification failed", exc_info=True)
                return None
            finally:
                if not keep:
                    notify_path.unlink(missing_ok=True)

    async def _deliver_restart_notification(self, data: dict) -> tuple[Optional[tuple[str, str, Optional[str]]], bool]:
        """One send of the requester notice: ``(delivered target or None, keep the marker)``."""
        from gateway.delivery import resolve_delivery_transport
        from gateway.run import _non_conversational_metadata
        platform_str = data.get("platform")
        chat_id = data.get("chat_id")
        thread_id = data.get("thread_id")
        if not platform_str or not chat_id:
            return None, False
        platform = Platform(platform_str)
        platform_cfg = self.config.platforms.get(platform)
        if not restart_notice_enabled(platform, platform_cfg, requested=True):
            logger.info("Restart notification suppressed: %s has gateway_restart_notification=false", platform_str)
            return None, False
        # Relay-aware transport over the REQUESTER'S profile adapter map; ``self.adapters`` is the
        # default profile's, so a secondary's "restarted" notice would leave through the wrong bot.
        transport = resolve_delivery_transport(
            platform, self.config, self._adapters_for_profile(self._marker_profile(data)))
        if transport is None:
            logger.info("Restart notification pending: no live transport for %s yet", platform_str)
            return None, True
        metadata = self._pending_marker_metadata(platform, chat_id, data, transport.adapter)
        if data.get("delivered_via_upstream_relay") is True:
            metadata = dict(metadata or {})
            for field in ("user_id", "scope_id"):
                if data.get(field):
                    metadata[field] = str(data[field])
        result = await transport.send(
            platform, str(chat_id), t("gateway.startup.restarted"),
            metadata=_non_conversational_metadata(metadata, platform=platform),
        )
        # adapter.send() catches provider errors (e.g. "Chat not found") and returns
        # SendResult(success=False) rather than raising, so inspect the result before claiming success.
        if _send_failed(result):
            # Kept only for the refusal the delivery ledger also leaves to a reconnect (the same decider):
            # ``retryable`` alone also covers permanent refusals such as "chat not found".
            from gateway.delivery_ledger import is_reconnect_only
            keep = is_reconnect_only(_send_error(result))
            logger.warning(
                "Restart notification to %s:%s was not delivered: %s%s", platform_str, chat_id,
                _send_error(result), " (kept; retried when the platform's send path is ready)" if keep else "",
            )
            return None, keep
        logger.info("Sent restart notification to %s:%s", platform_str, chat_id)
        return (str(platform_str), str(chat_id), str(thread_id) if thread_id else None), False

    async def _replay_restart_notices(self) -> None:
        await self._send_restart_notification(replay=True)
        await self._replay_pending_planned_restart_notification()

    def _schedule_restart_notice_replay(self) -> None:
        """Replay the owed restart notices (requester + planned-restart home channels) in the
        background: after a reconnect, and when an adapter's send path heals in place.

        Delivery must not hold up adapter recovery or other platforms' reconnects. The task runs in
        the boot pass's context (``_restart_notice_context``, captured when the boot pass reaches a notice):
        both markers are host-wide (they span every served profile and pick each target's own bot), and
        the trigger may fire inside a secondary profile's adapter task, whose scope must not leak in."""
        from gateway.run import _planned_restart_notification_pending, _restart_notification_pending
        context = self._restart_notice_context
        # Before the boot pass the markers are its to send: it reads ``_booted_from_restart`` from them, and
        # the planned-restart fan-out needs every served profile loaded. While this process is going down
        # for a restart, a marker on disk is the NEXT boot's.
        if context is None or getattr(self, "_restart_requested", False) or getattr(self, "_draining", False):
            return
        if not (_restart_notification_pending() or _planned_restart_notification_pending()):
            return
        task = self._retain_background_task(asyncio.get_running_loop().create_task(
            self._replay_restart_notices(), context=context.copy()))
        task.add_done_callback(self._late_failure_callback("restart notification replay failed"))

    def _home_channel_transports(self):
        """Yield ``(platform, platform_cfg, home, transport)`` for every home channel with a live transport."""
        for platform, platform_cfg in self.config.platforms.items():
            home = platform_cfg.home_channel
            if not home or not home.chat_id:
                continue
            transport = _safe_delivery_transport(platform, self.config, self.adapters)
            if transport is None:
                continue
            yield platform, platform_cfg, home, transport

    def _served_home_channel_configs(self):
        """``(profile, platform, platform_cfg)`` for every SERVED profile's configured home channel.

        ``self.config`` is the launch profile's alone, but one host process multiplexes every
        profile, so a host-wide notice built from it silently skips the others' channels. The
        secondary configs are the ones ``_load_secondary_profile_config`` already cached at
        adapter start; ``profile`` is ``None`` for the launch profile.
        """
        for platform, platform_cfg in self.config.platforms.items():
            yield None, platform, platform_cfg
        for profile, profile_cfg in (getattr(self, "_profile_configs", None) or {}).items():
            for platform, platform_cfg in profile_cfg.platforms.items():
                yield profile, platform, platform_cfg

    def _served_home_channel_transports(self):
        """``(profile, platform, platform_cfg, home, transport)`` for every served profile's home
        channel with a live transport — the launch profile's (``profile`` ``None``) first."""
        for platform, platform_cfg, home, transport in self._home_channel_transports():
            yield None, platform, platform_cfg, home, transport
        for profile, profile_cfg in (getattr(self, "_profile_configs", None) or {}).items():
            adapters = (getattr(self, "_profile_adapters", None) or {}).get(profile) or {}
            for platform, platform_cfg in profile_cfg.platforms.items():
                home = platform_cfg.home_channel
                if not home or not home.chat_id:
                    continue
                transport = _safe_delivery_transport(platform, profile_cfg, adapters, profile=profile)
                if transport is None:
                    continue
                yield profile, platform, platform_cfg, home, transport

    async def _send_home_channel_message(self, platform, home, transport, message: str, failure_fmt: str) -> bool:
        """Best-effort send to one home channel; True on success, failures logged with ``failure_fmt``."""
        from gateway.run import _non_conversational_metadata
        try:
            metadata = self._thread_metadata_for_target(platform, home.chat_id, home.thread_id, adapter=transport.adapter)
            if transport.is_relay:
                metadata = dict(metadata or {})
                if home.user_id:
                    metadata["user_id"] = home.user_id
                if home.scope_id:
                    metadata["scope_id"] = home.scope_id
            send_metadata = _non_conversational_metadata(metadata, platform=platform)
            if send_metadata is not None or transport.is_relay:
                result = await transport.send(platform, str(home.chat_id), message, metadata=send_metadata)
            else:
                result = await transport.adapter.send(str(home.chat_id), message)
            if _send_failed(result):
                logger.warning(failure_fmt, platform.value, home.chat_id, _send_error(result))
                return False
            return True
        except Exception as exc:
            logger.warning(failure_fmt, platform.value, home.chat_id, exc)
            return False

    _planned_restart_notice_lock: Optional[asyncio.Lock] = None

    async def _replay_pending_planned_restart_notification(self) -> None:
        """Send the planned-restart online notice to every home channel still owed one; clear
        ``.restart_pending.json`` only once all of them were reached.

        Runs from the boot pass and again from ``_install_reconnected_adapter``, so a home whose
        platform was down at boot gets its notice when the platform comes back (#112109). Delivered
        targets are recorded in the marker so neither a later replay nor the next process (if this
        one restarts first) notifies a home twice. The lock serializes a boot pass that outlived the
        restore gate against a concurrent reconnect replay.
        """
        from gateway.run import _planned_restart_notification_path
        from utils import atomic_json_write

        self._note_restart_notice_boot()
        if self._planned_restart_notice_lock is None:
            self._planned_restart_notice_lock = asyncio.Lock()
        async with self._planned_restart_notice_lock:
            path = _planned_restart_notification_path()
            if not path.exists():
                return
            try:
                data = json.loads(path.read_text(encoding="utf-8-sig"))
                delivered = {tuple(target) for target in data.get("delivered_targets", [])}
                # Owed targets come from config, not live transports: a removed home or one with pings off
                # (gateway_restart_notification) must not keep the marker alive forever.
                owed = {
                    _served_notice_target_key(
                        profile, platform.value, cfg.home_channel.chat_id, cfg.home_channel.thread_id)
                    for profile, platform, cfg in self._served_home_channel_configs()
                    if cfg.home_channel and cfg.home_channel.chat_id and restart_notice_enabled(platform, cfg)
                }
                delivered |= await self._send_home_channel_startup_notifications(skip_targets=delivered)
                if owed <= delivered:
                    path.unlink(missing_ok=True)
                    return
                data["delivered_targets"] = [list(target) for target in delivered]
                atomic_json_write(path, data, indent=None)
            except Exception:
                logger.warning("Planned-restart notification remains pending", exc_info=True)

    async def _send_home_channel_startup_notifications(
        self, *, skip_targets: Optional[set[tuple[str, str, Optional[str]]]] = None
    ) -> set[tuple[str, str, Optional[str]]]:
        """Notify EVERY served profile's configured home channels that the gateway is back online.

        Best-effort, once per home CHAT — several served profiles can share one chat (a single
        Telegram group for the whole host), and one host process restarting once owes that chat
        one notice. Accounting stays per profile so the marker's owed set still discharges.
        ``skip_targets`` lets startup avoid duplicate messages when a more specific restart
        notification is queued for the same chat.
        """
        delivered: set[tuple[str, str, Optional[str]]] = set()
        skipped = skip_targets or set()
        targets = list(self._served_home_channel_transports())
        # A chat already notified for ANOTHER profile is not notified again.
        notified_chats = {
            _delivery_target_key(platform.value, home.chat_id, home.thread_id, profile=profile)
            for profile, platform, _cfg, home, _transport in targets
            if _served_notice_target_key(profile, platform.value, home.chat_id, home.thread_id) in skipped
        }
        for profile, platform, platform_cfg, home, transport in targets:
            if not restart_notice_enabled(platform, platform_cfg):
                logger.info(
                    "Home-channel startup notification suppressed: restart pings are off for %s",
                    platform.value,
                )
                continue
            target = _served_notice_target_key(profile, platform.value, home.chat_id, home.thread_id)
            if target in skipped or target in delivered:
                continue
            chat = _delivery_target_key(platform.value, home.chat_id, home.thread_id, profile=profile)
            if chat in notified_chats:
                delivered.add(target)
                continue
            message = await asyncio.to_thread(_startup_online_message, profile)
            if await self._send_home_channel_message(
                platform, home, transport, message, "Home-channel startup notification failed for %s:%s: %s",
            ):
                notified_chats.add(chat)
                delivered.add(target)
                logger.info("Sent home-channel startup notification to %s:%s", platform.value, home.chat_id)
        return delivered

    async def _send_session_db_warning_notifications(self) -> None:
        """Broadcast a state.db failure warning to all home channels.

        When SessionDB init fails at gateway startup, messages may flow but nothing is persisted
        — /resume, /history, and session_search all silently break. Best-effort: failures are
        logged, not raised.

        See #88235.
        """
        error = getattr(self, "_session_db_init_error", None)
        if not error:
            return
        # Re-check the live store before warning: a startup `database is locked` routinely clears while
        # the adapters are still connecting, and a borrowed store handle comes back once its owner
        # releases it. The cache's opener clears ``_session_db_init_error`` on recovery, so a stale
        # startup failure must not be broadcast as current (#108031).
        if getattr(self, "_session_db_handle_cache", None) is not None:
            self._open_session_db_for_active_scope()
            error = self._session_db_init_error
            if not error:
                logger.info("state.db recovered before the home-channel warning went out; not broadcasting")
                return
        from hermes_constants import get_default_hermes_root, profile_cli_selector
        from storage_errors import classify_persistence_error
        cause = classify_persistence_error(error)
        # Copy-pasteable, so name the real store and pin the profile: a bare `hermes` follows
        # active_profile, which may be a different database (#105887).
        profile_arg = profile_cli_selector()
        if cause == "corrupt":
            from persistence_assembly import profile_scope, store_location
            db_path = store_location(profile_scope())
            backups_dir = get_default_hermes_root() / "backups"
            message = t("gateway.startup.db_corrupt", profile_arg=profile_arg, db_path=db_path, backups_dir=backups_dir)
        elif cause == "fts_index":
            # Index-scoped corruption: the message tables are not damaged, so the recover /
            # restore advice above would be destructive on a healthy file (#97794).
            message = t("gateway.startup.db_fts_corrupt", profile_arg=profile_arg)
        else:
            from storage_user_copy import describe_storage_failure
            failure = describe_storage_failure(error)
            # The cause table owns the remedy: for a held retired-WAL generation a bare `doctor --fix`
            # is the second-writer trap this notice used to send users into (#110054). Its copy is
            # user-phrased, so a store-level failure still gets the operator tail — this gateway
            # opened its store at startup and stays broken until it is restarted.
            action = failure.action
            if failure.cause not in _SELF_CLEARING_STORAGE_CAUSES:
                action = t("gateway.startup.db_then_restart", action=action, profile_arg=profile_arg)
            message = t("gateway.startup.db_unavailable", cause=failure.gloss, action=action)
        logger.warning("Broadcasting state.db failure warning to home channels: %s", error)
        from gateway.warning_notifications import present_notification
        for platform, _platform_cfg, home, transport in self._home_channel_transports():
            await present_notification(
                lambda: self._send_home_channel_message(
                    platform, home, transport, message, "state.db warning notification failed for %s:%s: %s"),
                platform=platform)
