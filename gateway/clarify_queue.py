from __future__ import annotations

import asyncio
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from enum import StrEnum
from functools import partial
import hashlib
import json
import logging
import math
from pathlib import Path
import re
import secrets
import time
from types import SimpleNamespace

from gateway import clarify_answer_message, reach
from gateway.commitments import STUCK_AFTER_SECONDS
from gateway.owner_identity import host_owner_subject
from gateway.push_notify import Kind, bot_identity, waiting_on_user
from gateway.session_authorities import owner_scope, served_profile_name, serving_authorities
from gateway.session_contract import SessionActor, SessionRef
from gateway.session_cron import owner_for_home
from gateway.session_persistence import authority_persistence
from hermes_cli.active_sessions import _FileLock
from hermes_cli.config_effective import load_user_config_effective
from hermes_dir_acl import make_user_dir
from persistence.core.errors import AuthorityRefusal
from tools import owner_decisions
from bots.roster_probe import BOT_CHAT_TITLE
from approval.clarify_gateway import labelled_answer, resolve_clarify_timeout
from bots.failure_reasons import HELD_NOT_SENT
from bots.dm_coordination import ScheduledRun, scheduled_run
from tools.clarify_tool import clean_answer
from utils import atomic_json_write

logger = logging.getLogger(__name__)

PENDING_LIMIT = 25
SWEEP_SECONDS = 5.0
ANSWER_LIMIT = 16384
_ID = re.compile(r"cq-[0-9a-f]{16}")
QUEUED = ("[Queued for the owner; the answer will come back as a new message in your Bot Chat. "
          "Do not ask again or wait for it: finish what you can without the answer.]")
FULL = (f"[Not queued: {PENDING_LIMIT} questions from this bot already wait for the owner. "
        "Continue without an answer.]")


class Origin(StrEnum):
    BOT = "bot"
    CRON = "cron"
    WEBHOOK = "webhook"
    CHILD = "child"
    OTHER = "other"


_ORIGIN_LABELS = {
    Origin.BOT: "a turn another bot started", Origin.CRON: "a scheduled job", Origin.WEBHOOK: "a webhook",
    Origin.CHILD: "a delegated task", Origin.OTHER: "a turn with no chat the owner could answer in",
}
_WEBHOOK_ORIGINS = frozenset({"webhook"})
_POST_PENDING = frozenset({"queued", "claimed"})
_PASSING_REFUSALS = frozenset({HELD_NOT_SENT, "runtime_draining", "storage_unavailable"})
_NAME_LIMIT = 200
_SUBJECT_LIMIT = 80


class Post(StrEnum):
    PENDING = "pending"
    LANDED = "landed"
    LOST = "lost"


@dataclass(frozen=True, slots=True)
class Question:
    prompt_id: str
    batch_id: str
    position: int
    origin: Origin
    question: str
    choices: tuple[str, ...]
    multi_select: bool
    created_at: float
    expires_at: float | None
    remind_at: float | None
    message: str | None = None
    savable: bool = True
    details: dict | None = None
    context: str | None = None
    in_chat: bool = False
    card_answer: dict | None = None

    @property
    def subject(self) -> str:
        line = next((line for raw in (self.context or "").splitlines()
                     if (line := " ".join(raw.split()).lstrip("#*->` "))), "")
        return line if len(line) <= _SUBJECT_LIMIT else line[:_SUBJECT_LIMIT - 1].rstrip() + "…"

    @property
    def titled(self) -> str:
        return f"{self.subject}: {self.question}" if self.subject else self.question

    @property
    def card_text(self) -> str:
        return self.question if self.in_chat or not self.context else f"{self.context}\n\n{self.question}"

    @classmethod
    def parse(cls, raw: dict) -> Question:
        return cls(**{**raw, "origin": Origin(raw["origin"]), "choices": tuple(raw["choices"])})

    def expired(self, now: float) -> bool:
        return self.expires_at is not None and self.expires_at <= now


def owns(prompt_id) -> bool:
    return isinstance(prompt_id, str) and _ID.fullmatch(prompt_id) is not None


def turn_origin(source) -> Origin:
    from gateway.session_ingress import admission_author
    platform = getattr(getattr(source, "platform", None), "value", None)
    if platform in _WEBHOOK_ORIGINS:
        return Origin.WEBHOOK
    author = admission_author.get() or {}
    return Origin.BOT if author.get("is_bot") or getattr(source, "is_bot", False) else Origin.OTHER


def _home(authority) -> Path:
    return authority_persistence(authority).scope.profile_dir


def bot_chat(authority):
    store = authority_persistence(authority)
    row = store.sessions.get_by_title(BOT_CHAT_TITLE)
    return None if row is None else store.sessions.get(store.lineage.tip(row.session_id))


def in_chat(authority, chat, session_id: str) -> bool:
    return authority_persistence(authority).lineage.tip(session_id) == chat.session_id


def _owner(home):
    bound = owner_for_home(home)
    return None if bound is None or bot_chat(bound[0]) is None else bound


def available(home) -> bool:
    return _owner(home) is not None


def attach(agent, home, origin: Origin):
    if "clarify" in (getattr(agent, "valid_tool_names", None) or ()):
        agent.clarify_queue = partial(enqueue, home, origin, run=scheduled_run(agent))
    return agent


def _root(home: Path) -> Path:
    return home / "runtime" / "clarify_queue"


@contextmanager
def _locked(home: Path):
    root = _root(home)
    make_user_dir(root, 0o700, parents=True, exist_ok=True)
    with _FileLock(root / ".lock"):
        yield root


def _read(path: Path) -> Question | None:
    try:
        return Question.parse(json.loads(path.read_text(encoding="utf-8-sig")))
    except FileNotFoundError:
        return None
    except (OSError, ValueError, TypeError, KeyError):
        logger.warning("Unreadable queued question %s", path.name, exc_info=True)
        return None


def _records(root: Path) -> list[Question]:
    found = (_read(path) for path in root.glob("cq-*.json"))
    return sorted((record for record in found if record), key=lambda r: (r.created_at, r.batch_id, r.position))


def _write(root: Path, record: Question) -> None:
    fields = asdict(record)
    if record.savable:  # a rolled-back build refuses unknown fields, so only the rare False is written
        del fields["savable"]
    for name in ("details", "context", "in_chat", "card_answer"):  # unset ones stay out for the same rollback reason
        if not fields[name]:
            del fields[name]
    atomic_json_write(root / f"{record.prompt_id}.json", fields, mode=0o600)


def _pending(home: Path) -> list[Question]:
    return [record for record in _records(_root(home)) if record.message is None]


def _shown(home: Path) -> list[Question]:
    pending = _pending(home)
    held = {record.batch_id for record in pending if record.details is not None}
    return [record for record in pending if record.batch_id not in held]


def _timeout_seconds(home: Path) -> int:
    return resolve_clarify_timeout(load_user_config_effective(home / "config.yaml"))


def _details_post(origin: Origin, run: ScheduledRun | None, batch_id: str, text: str | None) -> dict | None:
    """A scheduled run's own text is for the agent only: what it wrote beside its ask is posted to the owner's chat."""
    if origin is not Origin.CRON or run is None or not text:
        return None
    return {"job_id": run.job_id, "execution_id": f"ask:{batch_id}", "name": run.title[:_NAME_LIMIT],
            "text": text}


def enqueue(home, origin: Origin, questions: list[dict], details: str = "",
            *, run: ScheduledRun | None = None) -> dict | None:
    bound = _owner(home)
    if bound is None or not questions:
        return None
    authority, loop = bound
    home = _home(authority)
    now, timeout, batch_id = time.time(), _timeout_seconds(home), secrets.token_hex(8)
    from gateway.run import _redact_approval_command
    context = _redact_approval_command(details).strip() or None
    post = _details_post(origin, run, batch_id, context)
    records = [Question(
        prompt_id=f"cq-{secrets.token_hex(8)}", batch_id=batch_id, position=position, origin=origin,
        question=entry["question"], choices=tuple(entry["choices"] or ()), multi_select=bool(entry["multi_select"]),
        created_at=now, expires_at=now + timeout if timeout > 0 else None, remind_at=now + STUCK_AFTER_SECONDS,
        savable=entry.get("savable", True), details=post if position == 0 else None, context=context,
    ) for position, entry in enumerate(questions)]
    with _locked(home) as root:
        if len(_pending(home)) + len(records) > PENDING_LIMIT:
            return {"outcome": "undelivered", "notice": FULL}
        for record in records:
            _write(root, record)
    loop.call_soon_threadsafe(_announce, authority, records)
    logger.info("clarify.queued count=%d origin=%s batch=%s", len(records), origin.value, batch_id)
    return {"outcome": "queued", "notice": QUEUED}


def _card(record: Question, name: str, generation: int, now: float) -> dict:
    from gateway.run import _redact_approval_command
    card = {"kind": "clarify", "prompt_id": record.prompt_id, "execution_generation": generation,
            "question": _redact_approval_command(f"{name}: {record.card_text}"),
            "choices": [_redact_approval_command(choice) for choice in record.choices],
            "multi_select": record.multi_select}
    if record.expires_at is not None:
        card["timeout_s"] = max(0, math.ceil(record.expires_at - now))
    return card


def cards(authority, session_id: str, generation: int | None) -> tuple[dict, ...]:
    home = _home(authority)
    if not _root(home).is_dir() or not (pending := _shown(home)):
        return ()
    chat = bot_chat(authority)
    if chat is None or not in_chat(authority, chat, session_id):
        return ()
    name, now = bot_identity(authority)[1], time.time()
    return tuple(_card(record, name, generation or 0, now) for record in pending if not record.expired(now))


def _publish(authority, event_type: str, payload) -> None:
    chat = bot_chat(authority)
    if chat is None:
        return
    for session_id, live in list(authority.sessions.items()):
        if not in_chat(authority, chat, session_id):
            continue
        handle = authority._handle(SessionRef(authority.profile_id, session_id))
        with live.event_stream.lock:
            live.event_stream.publish(session_id, payload(handle.execution_generation or 0), event_type=event_type)


def _announce(authority, records: list[Question]) -> None:
    if records[0].details is not None:
        from gateway.session_runtime_workers import track_mutation
        track_mutation(authority, _release_logged(authority))
        return
    with owner_scope(authority):
        name, now = bot_identity(authority)[1], time.time()
        for record in records:
            _publish(authority, "clarify.request", partial(_card, record, name, now=now))
        chat = bot_chat(authority)
        if chat is not None:
            waiting_on_user(authority, chat.session_id, records[0].batch_id, Kind.CLARIFY, records[0].titled,
                            len(records) - 1)


async def _release_logged(authority) -> None:
    try:
        with owner_scope(authority):
            await release_held(authority)
    except Exception:
        logger.warning("Queued question details could not be posted yet", exc_info=True)


async def release_held(authority) -> None:
    home = _home(authority)
    for record in [record for record in _pending(home) if record.details is not None]:
        post = await _post_state(authority, record)
        if post is not Post.PENDING:
            _show(authority, home, record, in_chat=post is Post.LANDED)


def _details_key(record: Question) -> str:
    return hashlib.sha256(f"clarify-details:{record.batch_id}".encode()).hexdigest()


async def _post_state(authority, record: Question) -> Post:
    try:
        receipt = await bot_delivery(authority, {
            "id": _details_key(record), "message": record.details["text"], "cron_delivery": record.details})
    except AuthorityRefusal as exc:
        logger.debug("Details of queued batch %s were not posted (%s)", record.batch_id, exc.reason)
        return Post.PENDING if exc.reason in _PASSING_REFUSALS else Post.LOST
    except Exception:
        logger.warning("Details of queued batch %s have an unknown outcome", record.batch_id, exc_info=True)
        return Post.LOST
    if receipt.get("refused") is not True and receipt["status"] in _POST_PENDING:
        return Post.PENDING
    return Post.LANDED if receipt["status"] == "settled" else Post.LOST


def _show(authority, home: Path, record: Question, *, in_chat: bool) -> None:
    with _locked(home) as root:
        current = _read(root / f"{record.prompt_id}.json")
        if current is None or current.details is None:
            return
        now = time.time()
        held = [other for other in _records(root) if other.batch_id == current.batch_id and other.message is None]
        batch = [replace(
            other, details=None, context=other.context or current.details["text"], in_chat=in_chat,
            expires_at=None if other.expires_at is None else now + other.expires_at - other.created_at,
            remind_at=None if other.remind_at is None else now + STUCK_AFTER_SECONDS) for other in held]
        for shown in reversed(batch):  # position 0 holds the batch, so it is released last
            _write(root, shown)
    _announce(authority, batch)


def _withdraw(authority, record: Question) -> None:
    _publish(authority, "clarify.settled",
             lambda generation: {"prompt_id": record.prompt_id, "execution_generation": generation})


def _value(record: Question, answer: str):
    return clean_answer(labelled_answer(list(record.choices), record.multi_select, answer), record.multi_select)


def _answer_line(record: Question, answer: str) -> str:
    skipped = not answer.strip()
    return clarify_answer_message.answer_line(None if skipped else _value(record, answer), skipped)


def _card_answer(record: Question, answer: str) -> dict | None:
    value = _value(record, answer) if answer.strip() else None
    choices = value if isinstance(value, list) else [value] if value else []
    return {"question_id": record.prompt_id, "question": record.question, "choices": choices} if choices else None


def _remember(home: Path, record: Question, answer: str) -> None:
    if not record.savable or record.origin is Origin.WEBHOOK or not answer.strip():
        return
    owner_decisions.record_answer(home, record.question, record.choices, _value(record, answer),
                                  f"clarify:{record.prompt_id}")


def _message(record: Question, answer_line: str, still_waiting: int) -> str:
    return clarify_answer_message.compose(
        record.prompt_id, _ORIGIN_LABELS[record.origin], record.titled, answer_line, still_waiting,
        untrusted=record.origin is Origin.WEBHOOK)


def _resolve(home: Path, prompt_id: str, answer: str | None) -> tuple[Question, bool] | None:
    with _locked(home) as root:
        record = _read(root / f"{prompt_id}.json")
        if record is None or record.message is not None:
            return None
        expired = answer is None or record.expired(time.time())
        line = clarify_answer_message.EXPIRED if expired else _answer_line(record, answer)
        siblings = sum(1 for other in _pending(home)
                       if other.batch_id == record.batch_id and other.prompt_id != prompt_id)
        record = replace(record, message=_message(record, line, siblings),
                         card_answer=None if expired else _card_answer(record, answer))
        _write(root, record)
    return record, expired


def answer(authority, session_id: str, prompt_id: str, response) -> dict:
    if (not isinstance(response, dict) or set(response) != {"answer"} or not isinstance(response["answer"], str)
            or len(response["answer"]) > ANSWER_LIMIT):
        raise AuthorityRefusal("invalid_params")
    chat = bot_chat(authority)
    if chat is None or not in_chat(authority, chat, session_id):
        raise AuthorityRefusal("permission_denied")
    settled = _resolve(_home(authority), prompt_id, response["answer"])
    if settled is None:
        return {"status": "already_resolved", "prompt_id": prompt_id}
    record, expired = settled
    if not expired:
        _remember(_home(authority), record, response["answer"])
    _withdraw(authority, record)
    from gateway.session_runtime_workers import track_mutation
    track_mutation(authority, deliver_resolved(authority))
    return {"status": "already_resolved" if expired else "resolved", "prompt_id": prompt_id}


async def bot_delivery(authority, params: dict, *, card_answer: dict | None = None) -> dict:
    from gateway.session_bot import deliver
    chat = bot_chat(authority)
    actor = SessionActor((chat and chat.user_id) or host_owner_subject(), authority.profile_id,
                         frozenset({"session:create", "session:read", "session:submit"}), "clarify-queue")
    return await deliver(SimpleNamespace(authority=authority, actor=actor),
                         {"profile": served_profile_name(_home(authority)), **params}, card_answer=card_answer)


async def _deliver(authority, record: Question) -> None:
    receipt = await bot_delivery(authority, {
        "id": hashlib.sha256(record.prompt_id.encode()).hexdigest(), "message": record.message},
        card_answer=record.card_answer)
    if receipt.get("refused") is True:
        logger.warning("Owner answer %s was refused for good (%s)", record.prompt_id, receipt.get("reason"))


async def deliver_resolved(authority) -> None:
    # The delivery id is the question's, so a retry after a crash or a refusal admits it at most once.
    home = _home(authority)
    for record in [record for record in _records(_root(home)) if record.message is not None]:
        try:
            await _deliver(authority, record)
        except AuthorityRefusal as exc:
            logger.debug("Owner answer %s waits for a retry (%s)", record.prompt_id, exc.reason)
            continue
        (_root(home) / f"{record.prompt_id}.json").unlink(missing_ok=True)


async def _remind(authority, home: Path, now: float) -> None:
    due: dict[str, list[Question]] = {}
    for record in _shown(home):
        if record.remind_at is not None and record.remind_at <= now:
            due.setdefault(record.batch_id, []).append(record)
    chat = bot_chat(authority)
    if not due or chat is None:
        return
    name = bot_identity(authority)[1]
    for batch_id, records in due.items():
        more = f" (and {len(records) - 1} more)" if len(records) > 1 else ""
        await reach.offer(home, reach.Offer(
            producer_key=f"clarify:{batch_id}", domain="clarify", kind=reach.OfferKind.NOTIFY,
            consent=reach.Consent.REQUESTED, title=f"{name} is still waiting for your answer",
            body=f"Still waiting for your answer: {records[0].titled}{more}",
            lane=reach.DurableLane(session_id=chat.session_id)))
        with _locked(home) as root:
            for record in records:
                current = _read(root / f"{record.prompt_id}.json")
                if current is not None:
                    _write(root, replace(current, remind_at=None))


async def sweep(authority, now: float) -> None:
    home = _home(authority)
    if not _root(home).is_dir():
        return
    for record in _shown(home):
        if record.expired(now) and (settled := _resolve(home, record.prompt_id, None)):
            _withdraw(authority, settled[0])
    await deliver_resolved(authority)
    await release_held(authority)
    await _remind(authority, home, now)


async def run_watcher(runner) -> None:
    while runner._running:
        for authority in serving_authorities(runner):
            try:
                if not _root(_home(authority)).is_dir():
                    continue
                with owner_scope(authority):
                    await sweep(authority, time.time())
            except Exception:
                logger.warning("Queued question sweep failed", exc_info=True)
        await asyncio.sleep(SWEEP_SECONDS)
