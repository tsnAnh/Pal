from __future__ import annotations

import logging
import sqlite3
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from agent.redact import redact_approval_display
from gateway import device_registry, push_apns, push_health, turn_provenance
from gateway.device_presence import anyone_attentive, served_authorities
from gateway.response_filters import is_intentional_silence_response

logger = logging.getLogger(__name__)

TITLE_LIMIT = 60
BODY_LIMIT = 140
WORKERS = 2
BRAND_NAME = "Pal"


class Kind(StrEnum):
    FINISHED = "finished"
    FAILED = "failed"
    APPROVAL = "approval"
    CLARIFY = "clarify"


FAILED_BODY = "Stopped with a problem"
EMPTY_QUESTION_BODY = "is waiting for you"
COMPLETION_KINDS = {"complete": Kind.FINISHED, "error": Kind.FAILED}


@dataclass(frozen=True, slots=True)
class Notice:
    kind: Kind
    session_id: str
    claim_key: str
    text: str = ""
    more: int = 0


_executor_lock = threading.Lock()
_executor: ThreadPoolExecutor | None = None
_noted_unconfigured = False
_health_listener: Callable[[object, device_registry.PushConfigError], None] | None = None


def set_health_listener(listener: Callable[[object, device_registry.PushConfigError], None] | None) -> None:
    global _health_listener
    _health_listener = listener


def _submit(job: Callable[[], object], label: str) -> None:
    global _executor
    with _executor_lock:
        if _executor is None:
            _executor = ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="push-notify")
        executor = _executor
    try:
        executor.submit(_run, job, label)
    except RuntimeError:
        logger.debug("Push notifications are shutting down; dropped a %s event", label)


def _run(job: Callable[[], object], label: str) -> None:
    try:
        job()
    except Exception:
        logger.warning("Push notification for a %s event failed", label, exc_info=True)


def _field(row, name: str):
    try:
        return row[name]
    except (KeyError, IndexError, TypeError):
        return None


def turn_finished(authority, session_id: str, row, complete: dict) -> None:
    _run(lambda: _settle_turn(authority, session_id, row, complete), "turn")


def _settle_turn(authority, session_id: str, row, complete: dict) -> None:
    admission_id = _field(row, "admission_id")
    if not admission_id:
        return
    answer = turn_provenance.settle(authority, session_id, row)
    kind = COMPLETION_KINDS.get(complete.get("status"))
    if kind is None or not answer.for_owner:
        return
    text = complete.get("text")
    reply = text if isinstance(text, str) else ""
    if kind is Kind.FINISHED and (is_intentional_silence_response(reply) or not _first_line(reply)):
        return
    notice = Notice(kind, session_id, f"{session_id}:turn:{admission_id}", reply)
    _submit(lambda: _announce_turn(authority, notice, answer), kind.value)


def _announce_turn(authority, notice: Notice, answer: turn_provenance.Answer) -> None:
    if turn_provenance.peer_session(authority, notice.session_id):
        return
    if notice.kind is Kind.FINISHED and turn_provenance.still_working(authority, notice.session_id, answer):
        return
    deliver(authority, notice, time.time())


def waiting_on_user(authority, session_id: str, prompt_id: str, kind: Kind, question: str = "", more: int = 0) -> None:
    _enqueue(authority, Notice(kind, session_id, f"{session_id}:{kind.value}:{prompt_id}", question, more))


def _enqueue(authority, notice: Notice) -> None:
    _submit(lambda: deliver(authority, notice, time.time()), notice.kind.value)


def badge_cleared(authority) -> None:
    _submit(lambda: clear_badge(authority), "badge")


def notifications_flag(cfg) -> bool:
    from utils import is_truthy_value
    section = cfg.get("bot_mode") if isinstance(cfg, dict) else None
    if not isinstance(section, dict):
        return True
    return is_truthy_value(section.get("notifications", True))


def notifications_enabled(authority) -> bool:
    from gateway.session_authorities import owner_scope
    from hermes_cli.config_effective import load_user_config_effective
    home = Path(str(authority.profile_id))
    if not home.is_absolute() or not home.is_dir():
        return False
    with owner_scope(authority):
        return notifications_flag(load_user_config_effective(home / "config.yaml"))


def bot_identity(authority) -> tuple[str, str]:
    from hermes_cli.profiles import read_profile_meta
    from hermes_constants import profile_name_for_home
    home = Path(str(authority.profile_id))
    profile = profile_name_for_home(home) or "default"
    meta = read_profile_meta(home)
    name = meta["bot_title"] or meta["display_name"] or (BRAND_NAME if profile == "default" else _readable(profile))
    return profile, name


def _readable(profile: str) -> str:
    words = " ".join(profile.replace("-", " ").replace("_", " ").split())
    return " ".join(word[:1].upper() + word[1:] for word in words.split()) or profile


def _first_line(text: str, limit: int = BODY_LIMIT) -> str:
    for line in text.splitlines():
        collapsed = " ".join(line.split())
        if collapsed:
            return collapsed if len(collapsed) <= limit else collapsed[:limit - 1].rstrip() + "…"
    return ""


def _body(notice: Notice) -> str:
    if notice.kind is Kind.FAILED:
        return FAILED_BODY
    suffix = f" (+{notice.more} more)" if notice.more else ""
    safe = redact_approval_display(notice.text, force=True, prose=notice.kind is not Kind.APPROVAL)
    line = _first_line(safe, BODY_LIMIT - len(suffix))
    return line + suffix if line else EMPTY_QUESTION_BODY


def _payload(notice: Notice, profile: str, name: str) -> dict:
    alert = {"title": name[:TITLE_LIMIT], "body": _body(notice)}
    return {"aps": {"alert": alert, "sound": "default", "thread-id": profile, "mutable-content": 1},
            "profile": profile, "session_id": notice.session_id}


def _note_unconfigured() -> None:
    global _noted_unconfigured
    if not _noted_unconfigured:
        _noted_unconfigured = True
        logger.info("Push notifications are not sent: set push.apns.key_id and push.apns.team_id in config.yaml "
                    "and %s or %s in .env", push_apns.KEY_ENV, push_apns.KEY_PATH_ENV)


def deliver(authority, notice: Notice, now: float) -> int:
    if not notifications_enabled(authority):
        return 0
    if anyone_attentive(served_authorities(authority), now):
        return 0
    root = device_registry.install_root(authority.profile_id)
    config = push_apns.load_config(root)
    if config is None:
        _note_unconfigured()
        return 0
    targets = device_registry.push_targets(root)
    if not targets:
        return 0
    try:
        client = push_apns.shared_client(config)
    except push_apns.ApnsUnavailable:
        return 0
    if not device_registry.claim_push(root, f"{authority.profile_id}:{notice.claim_key}", now):
        return 0
    profile, name = bot_identity(authority)
    payload = _payload(notice, profile, name)
    payload["aps"]["badge"] = device_registry.next_badge(root)
    return _send_all(authority, root, client, targets, payload, now)


def clear_badge(authority) -> int:
    root = device_registry.install_root(authority.profile_id)
    if not device_registry.clear_badge(root):
        return 0
    config = push_apns.load_config(root)
    if config is None:
        return 0
    targets = device_registry.push_targets(root)
    if not targets:
        return 0
    try:
        client = push_apns.shared_client(config)
    except push_apns.ApnsUnavailable:
        return 0
    return _send_all(authority, root, client, targets, {"aps": {"badge": 0}}, time.time())


Route = tuple[str, str]


def _known_config_errors(root, fingerprint: str) -> dict[Route, device_registry.PushConfigError]:
    try:
        errors = device_registry.push_config_errors(root)
        if any(error.fingerprint != fingerprint for error in errors):
            device_registry.discard_push_config_errors_except(root, fingerprint)
    except (sqlite3.Error, OSError):
        logger.warning("Could not read the recorded push configuration errors")
        return {}
    return {(error.environment, error.topic): error for error in errors if error.fingerprint == fingerprint}


def _record_config_error(authority, root, route: Route, reason: str, fingerprint: str,
                         now: float) -> device_registry.PushConfigError | None:
    try:
        first = device_registry.record_push_config_error(
            root, environment=route[0], topic=route[1], reason=reason, fingerprint=fingerprint, now=now)
        error = _known_config_errors(root, fingerprint).get(route)
    except (sqlite3.Error, OSError):
        logger.warning("Could not record the push configuration error for %s devices", route[0])
        return None
    if first and error is not None and _health_listener is not None:
        _health_listener(authority, error)
    return error


def _clear_config_error(root, route: Route) -> None:
    try:
        device_registry.clear_push_config_error(root, environment=route[0], topic=route[1])
    except (sqlite3.Error, OSError):
        logger.warning("Could not clear the recorded push configuration error for %s devices", route[0])
        return
    logger.info("Push to %s devices works again", route[0])


def _send_all(authority, root, client, targets, payload: dict, now: float) -> int:
    known = _known_config_errors(root, client.fingerprint)
    delivered = 0
    for target in targets:
        route = (target.environment, client.topic_for(target))
        recorded = known.get(route)
        if recorded is not None and push_health.is_held(recorded, now):
            continue
        result = client.send(target, payload)
        if result.outcome is push_apns.Outcome.DELIVERED:
            delivered += 1
            if known.pop(route, None) is not None:
                _clear_config_error(root, route)
        elif result.outcome is push_apns.Outcome.TOKEN_DEAD:
            try:
                device_registry.drop_push_token(root, target.token)
            except (sqlite3.Error, OSError):
                logger.warning("Could not drop the dead push token of device %s", target.device_id)
        elif result.outcome is push_apns.Outcome.CONFIG_ERROR:
            error = _record_config_error(authority, root, route, result.reason, client.fingerprint, now)
            if error is not None:
                known[route] = error
    return delivered
