from __future__ import annotations

import asyncio
import hashlib
import logging
from dataclasses import replace
from enum import StrEnum
from functools import partial
from pathlib import Path

from gateway import clarify_queue, connector_answer_message
from gateway.push_notify import Kind, bot_identity, waiting_on_user
from gateway.session_authorities import owner_scope, serving_authorities
from gateway.session_contract import SessionRef
from gateway.session_cron import admit_local_delivery
from gateway.session_iphone_toolset import OWNER_APP_KINDS, SessionKind
from gateway.session_mcp_action_controls import chat_kind
from gateway.session_persistence import authority_persistence
from gateway.session_runtime_workers import track_mutation
from persistence.core.errors import AuthorityRefusal
from tools.connector_access import catalog, grants, record, requests, upgrade
from tools.connector_access.record import AccessUnreadable
from tools.connector_access.requests import BOT_CHAT, Outcome, Request

logger = logging.getLogger(__name__)

SWEEP_SECONDS = 2.0
_PRODUCER = "connector-permission"


class Decision(StrEnum):
    ALLOW = "allow"
    DENY = "deny"


class Answered(StrEnum):
    ALLOWED = "allowed"
    DENIED = "denied"
    NOT_CONNECTED = "not_connected"
    ALREADY_RESOLVED = "already_resolved"


def _home(authority) -> Path:
    return authority_persistence(authority).scope.profile_dir


def _connected(request: Request) -> bool:
    return request.hosted or catalog.find(request.connector).connected


def _shown_in(authority, request: Request, session_id: str) -> bool:
    if request.placed_in is None:
        return False
    if request.placed_in != BOT_CHAT:
        lineage = authority_persistence(authority).lineage
        return lineage.tip(request.placed_in) == lineage.tip(session_id)
    chat = clarify_queue.bot_chat(authority)
    return chat is not None and clarify_queue.in_chat(authority, chat, session_id)


def _place(authority, request: Request) -> str:
    if not request.lane:
        return BOT_CHAT
    session_id = next((sid for sid, live in list(authority.sessions.items())
                       if live.route == request.lane and live.source is not None), None)
    kind = None if session_id is None else chat_kind(authority, session_id)
    return session_id if kind in OWNER_APP_KINDS - {SessionKind.BOT_CHAT} else BOT_CHAT


def _card(request: Request, name: str, connected: bool, generation: int) -> dict:
    from gateway.run import _redact_approval_command
    return {
        "kind": "form", "prompt_id": request.prompt_id, "execution_generation": generation, "form_kind": "permission",
        "title": f"{name} wants to use {request.name}", "purpose": _redact_approval_command(request.reason),
        "service": request.connector, "service_name": request.name, "fields": [], "connected": connected,
        "capabilities": list(catalog.capabilities(request.connector)), "created_at": request.created_at,
        "waiting": [{"origin": ask.origin.value, "name": ask.label or None, "since": ask.at} for ask in request.asks]}


def cards(authority, session_id: str, generation: int | None) -> tuple[dict, ...]:
    home = _home(authority)
    if not requests.folder(home).is_dir():
        return ()
    shown = [request for request in requests.pending(home) if _shown_in(authority, request, session_id)]
    if not shown:
        return ()
    with owner_scope(authority):
        name = bot_identity(authority)[1]
        return tuple(_card(request, name, _connected(request), generation or 0) for request in shown)


def _publish(authority, request: Request, event_type: str, payload) -> None:
    authority.connector_request_revision += 1
    for session_id, live in list(authority.sessions.items()):
        if not _shown_in(authority, request, session_id):
            continue
        handle = authority._handle(SessionRef(authority.profile_id, session_id))
        with live.event_stream.lock:
            live.event_stream.publish(session_id, payload(handle.execution_generation or 0), event_type=event_type)


def _show_new(authority, home: Path) -> None:
    for request in requests.pending(home):
        if request.placed_in is not None:
            continue
        chat = _place(authority, request)
        with requests.locked(home):
            current = requests.load(home, request.prompt_id)
            if current is None or current.outcome is not None:
                continue
            twin = next((other for other in requests.pending(home)
                         if other.connector == current.connector and other.placed_in == chat), None)
            if twin is None:
                shown = replace(current, placed_in=chat)
            else:
                shown = twin.joined(current.asks, current.reason, current.asked_directly)
                requests.drop(home, current.prompt_id)
            requests.save(home, shown)
        name = bot_identity(authority)[1]
        _publish(authority, shown, "form.request", partial(_card, shown, name, _connected(shown)))
        if twin is None:
            target = clarify_queue.bot_chat(authority) if chat == BOT_CHAT else None
            session_id = target.session_id if target is not None else chat
            if session_id:
                waiting_on_user(authority, session_id, shown.prompt_id, Kind.CLARIFY, f"{name} wants to use {shown.name}")


def _denied_in(authority, request: Request) -> tuple[str, ...]:
    chats = {ask.chat for ask in request.asks if ask.chat}
    chats.add(BOT_CHAT if request.placed_in in (None, BOT_CHAT) else request.asks[0].chat)
    chats |= {live.route for session_id, live in list(authority.sessions.items())
              if live.route and _shown_in(authority, request, session_id)}
    return tuple(sorted(chats))


def _settle(authority, home: Path, prompt_id: str, outcome: Outcome) -> bool:
    with requests.locked(home):
        request = requests.load(home, prompt_id)
        if request is None or request.outcome is not None:
            return False
        if outcome is Outcome.DENIED:
            requests.remember_denied(home, request, _denied_in(authority, request))
        requests.save(home, replace(request, outcome=outcome))
    _publish(authority, request, "form.settled", lambda generation: {
        "prompt_id": prompt_id, "execution_generation": generation, "status": outcome.value})
    return True


def _allow(authority, home: Path, connector: str) -> None:
    with requests.locked(home):
        requests.forget_denied(home, connector)
    for request in requests.pending(home):
        if request.connector == connector:
            _settle(authority, home, request.prompt_id, Outcome.ALLOWED)


def answer(authority, session_id: str, prompt_id: str, decision: Decision) -> Answered:
    home = _home(authority)
    request = requests.load(home, prompt_id) if requests.owns(prompt_id) else None
    if request is None or request.outcome is not None:
        return Answered.ALREADY_RESOLVED
    if not _shown_in(authority, request, session_id):
        raise AuthorityRefusal("permission_denied")
    bot = record.bot_of(home)
    if decision is Decision.ALLOW:
        if not _connected(request):
            return Answered.NOT_CONNECTED
        grants.set_allowed(bot, request.connector, True)
        _allow(authority, home, request.connector)
    else:
        if request.connector in record.access_of(grants.bots(), bot).allowed and not _connected(request):
            grants.set_allowed(bot, request.connector, False)
        if not _settle(authority, home, prompt_id, Outcome.DENIED):
            return Answered.ALREADY_RESOLVED
    track_mutation(authority, deliver_answers(authority))
    return Answered.ALLOWED if decision is Decision.ALLOW else Answered.DENIED


async def _deliver(authority, request: Request) -> bool:
    message = connector_answer_message.compose(request, request.outcome)
    if request.placed_in in (None, BOT_CHAT):
        receipt = await clarify_queue.bot_delivery(authority, {
            "id": hashlib.sha256(request.prompt_id.encode()).hexdigest(), "message": message})
        if receipt.get("refused") is True:
            logger.warning("Connector answer %s was refused for good (%s)", request.prompt_id, receipt.get("reason"))
        return True
    chat = authority_persistence(authority).lineage.tip(request.placed_in)
    return await admit_local_delivery(authority, chat, message, None, _PRODUCER, request.prompt_id)


async def deliver_answers(authority) -> None:
    home = _home(authority)
    for request in [request for request in requests.every(home) if request.outcome is not None]:
        try:
            delivered = await _deliver(authority, request)
        except (AuthorityRefusal, KeyError) as exc:
            logger.debug("Connector answer %s waits for a retry (%r)", request.prompt_id, exc)
            continue
        if delivered:
            requests.drop(home, request.prompt_id)
        else:
            with requests.locked(home):
                requests.save(home, replace(request, placed_in=BOT_CHAT))


def _settle_granted(authority, home: Path) -> None:
    waiting = requests.pending(home)
    if not waiting:
        return
    access = record.access_of(grants.bots(), record.bot_of(home))
    for connector in {request.connector for request in waiting if access.allows(request.connector) and _connected(request)}:
        _allow(authority, home, connector)


def _keep_hosted(home: Path) -> None:
    bot = record.bot_of(home)
    if record.access_of(grants.bots(), bot).hosted_pending:
        upgrade.settle_hosted(bot)


async def sweep(authority) -> None:
    home = _home(authority)
    if not requests.folder(home).is_dir():
        return
    _show_new(authority, home)
    try:
        _settle_granted(authority, home)
    except AccessUnreadable:
        logger.warning("Connector requests of %s wait: the permissions could not be read", home.name)
    await deliver_answers(authority)


async def run_watcher(runner) -> None:
    kept: set[str] = set()
    while runner._running:
        for authority in serving_authorities(runner):
            home = _home(authority)
            if str(home) in kept and not requests.folder(home).is_dir():
                continue
            try:
                with owner_scope(authority):
                    if str(home) not in kept:
                        kept.add(str(home))
                        await asyncio.to_thread(_keep_hosted, home)
                    await sweep(authority)
            except Exception:
                logger.warning("Connector request sweep failed", exc_info=True)
        await asyncio.sleep(SWEEP_SECONDS)
