from __future__ import annotations

import json
import threading
import time
from collections import OrderedDict
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from enum import StrEnum

from agent.completion_notices.rendering import is_child_process_notification
from agent.subagents.background import units_for_session
from gateway.session_persistence import authority_persistence
from persistence.authority.vocabulary import CRON_PRINCIPAL_ID
from session_rules.automation import automation_descriptor
from terminal_backends.process_registry import process_registry

RESULT_PRODUCERS = frozenset({"completion", "async_delegation"})
NOTICE_PRODUCERS = frozenset({"watch_match", "watch_disabled", "heartbeat"})
MACHINE_PRINCIPALS = frozenset({CRON_PRINCIPAL_ID, "api"})
MACHINE_PRINCIPAL_PREFIXES = ("messaging:", "automation:")
MACHINE_PAYLOAD_MARKERS = ("native_text_v1", "api_turn_v1", "kanban_card_v1", "hermes_launched")
HOSTED_REQUEST_PREFIX = "hosted:"
PEER_SESSION_SOURCE = "a2a"
ADMISSION_GRACE_SECONDS = 60.0
REMEMBERED_WORK = 2048


class TurnOrigin(StrEnum):
    OWNER = "owner"
    CONTINUATION = "continuation"
    MACHINE = "machine"


@dataclass(frozen=True, slots=True)
class TurnSource:
    origin: TurnOrigin
    work_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Request:
    key: str
    owner: bool


@dataclass(frozen=True, slots=True)
class Work:
    work_id: str
    running: bool
    ended_at: float = 0.0


@dataclass(frozen=True, slots=True)
class Answer:
    request: Request
    for_owner: bool
    running: bool = False
    ended: frozenset[str] = frozenset()


_lock = threading.Lock()
_requests: OrderedDict[str, Request] = OrderedDict()


def _identity(raw) -> tuple[str, str] | None:
    try:
        parts = json.loads(raw) if isinstance(raw, str) else None
    except ValueError:
        return None
    if not isinstance(parts, list) or len(parts) != 3 or not all(isinstance(part, str) for part in parts[:2]):
        return None
    return parts[0], parts[1]


def turn_source(row: Mapping) -> TurnSource:
    payload = row.get("payload") or {}
    principal = row.get("principal_id") or ""
    descriptor = automation_descriptor(payload)
    if descriptor:
        raws = descriptor.get("identities") or [descriptor.get("identity")]
        identities = [identity for identity in map(_identity, raws) if identity]
        work_ids = tuple(work for producer, work in identities if producer in RESULT_PRODUCERS | NOTICE_PRODUCERS)
        delivers_result = ("local_automation_v1" in payload and bool(identities)
                           and all(producer in RESULT_PRODUCERS for producer, _ in identities))
        return TurnSource(TurnOrigin.CONTINUATION if delivers_result else TurnOrigin.MACHINE, work_ids)
    machine = (principal in MACHINE_PRINCIPALS or principal.startswith(MACHINE_PRINCIPAL_PREFIXES)
               or any(marker in payload for marker in MACHINE_PAYLOAD_MARKERS)
               or str(row.get("request_id") or "").startswith(HOSTED_REQUEST_PREFIX))
    return TurnSource(TurnOrigin.MACHINE if machine else TurnOrigin.OWNER)


def _session_work(route: str, session_id: str) -> list[Work]:
    if not route:
        return []
    work = [Work(entry["session_id"], entry["status"] == "running", entry.get("exited_at") or 0.0)
            for entry in process_registry.list_sessions(session_key=route)
            if entry.get("notify_on_complete") and not is_child_process_notification(entry)
            and not process_registry.is_completion_consumed(entry["session_id"])]
    work += [Work(*unit) for unit in units_for_session(route, session_id)]
    return work


def settle(authority, session_id: str, row: Mapping) -> Answer:
    source = turn_source(row)
    live = authority.sessions.get(session_id)
    work = _session_work(live.route if live is not None else "", session_id)
    with _lock:
        inherited = next((_requests[work_id] for work_id in source.work_ids if work_id in _requests), None)
        request = inherited or Request(str(row.get("admission_id")), source.origin is not TurnOrigin.MACHINE)
        for item in work:
            if inherited is not None or item.work_id not in source.work_ids:
                _requests.setdefault(item.work_id, request)
        while len(_requests) > REMEMBERED_WORK:
            _requests.popitem(last=False)
        mine = [item for item in work if _requests.get(item.work_id) == request]
    recent = time.time() - ADMISSION_GRACE_SECONDS
    return Answer(
        request, source.origin is not TurnOrigin.MACHINE and request.owner,
        any(item.running for item in mine),
        frozenset(item.work_id for item in mine
                  if not item.running and item.ended_at > recent and item.work_id not in source.work_ids))


def still_working(authority, session_id: str, answer: Answer) -> bool:
    if answer.running:
        return True
    admitted: set[str] = set()
    for record in authority_persistence(authority).admissions.list(session_id=session_id, pending_only=False):
        source = turn_source(asdict(record))
        if source.origin is not TurnOrigin.CONTINUATION:
            continue
        admitted.update(source.work_ids)
        if record.status == "queued":
            with _lock:
                if any(_requests.get(work_id) == answer.request for work_id in source.work_ids):
                    return True
    return bool(answer.ended - admitted)


def peer_session(authority, session_id: str) -> bool:
    record = authority_persistence(authority).sessions.get(session_id)
    return record is not None and record.source == PEER_SESSION_SOURCE
