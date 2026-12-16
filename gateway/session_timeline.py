import asyncio
import base64
import binascii
import hashlib
import json
import threading
from collections import OrderedDict
from dataclasses import dataclass, replace
from functools import partial

from gateway.session_busy_controls import authorize
from persistence.conversation.messages import ConversationRequest, ResumeTooLarge, TranscriptView
from persistence.core.errors import AuthorityRefusal as RuntimeStoreError
from persistence.core.identity import MessageId, SessionId

TIMELINE_FIELDS = frozenset({'session_id', 'profile', 'before', 'limit'})
DEFAULT_LIMIT = 40
MAX_LIMIT = 100
PAGE_BYTES = 2 * 1024 * 1024
_CURSOR_TAG = 'tl1.'
_CURSOR_MAX_CHARS = 512
_CACHE_SESSIONS = 16
_CACHE_BYTES = 32 * 1024 * 1024


@dataclass(frozen=True)
class Base:
    mark: tuple
    state: tuple
    built: object
    limit: int


@dataclass(frozen=True)
class Timeline:
    revision: str
    entries: tuple
    index: dict
    sizes: tuple
    size: int
    base: Base | None = None


class _TimelineCache:
    def __init__(self, sessions, budget):
        self._sessions, self._budget = sessions, budget
        self._items = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key, revision):
        with self._lock:
            timeline = self._items.get(key)
            if timeline is None or timeline.revision != revision:
                return None
            self._items.move_to_end(key)
            return timeline

    def latest(self, key):
        with self._lock:
            return self._items.get(key)

    def put(self, key, timeline):
        with self._lock:
            self._items.pop(key, None)
            if timeline.size > self._budget:
                return
            self._items[key] = timeline
            while len(self._items) > self._sessions or sum(t.size for t in self._items.values()) > self._budget:
                self._items.popitem(last=False)


_CACHE = _TimelineCache(_CACHE_SESSIONS, _CACHE_BYTES)


def handlers(connection):
    return {'session.timeline': partial(timeline, connection)}


def _mark(db, target):
    return db.conversation_revision(SessionId(target), include_lineage=True).as_tuple()


def _digest(mark):
    return hashlib.sha256(repr(mark).encode()).hexdigest()[:24]


def _within_resume_limit(db, target, limit):
    try:
        db.assert_resume_safe(SessionId(target), max_messages=limit)
    except ResumeTooLarge:
        return False
    return True


def _conversation(db, target, request):
    return [message.as_openai_message() for message in db.read_conversation(SessionId(target), request)]


def _read_display(db, target, limit):
    live = _conversation(db, target, ConversationRequest(include_row_ids=True))
    live_ids = {row['_row_id'] for row in live}
    if not _within_resume_limit(db, target, limit):
        return live, live_ids, False
    whole = ConversationRequest(view=TranscriptView.DISPLAY, include_lineage=True, include_row_ids=True)
    return _conversation(db, target, whole), live_ids, True


def _display_rows(db, target):
    from storage_limits import resolved_max_resume_messages
    return _read_display(db, target, resolved_max_resume_messages())[:2]


def _state(db, target, mark):
    return db.transcript_cursor_state(SessionId(target), MessageId(mark[2]), list(mark[0]))


def _timeline(db, target, mark, state, built, limit, kept=None):
    fresh = tuple(len(json.dumps(entry, default=str)) + 2 for entry in built.entries[len(kept or ()):])
    sizes = (kept or ()) + fresh
    steady = _mark(db, target) == mark and _state(db, target, mark) == state
    return Timeline(_digest(mark), built.entries, {entry['id']: n for n, entry in enumerate(built.entries)}, sizes,
                    sum(sizes), Base(mark, state, built, limit) if steady else None)


def _build_full(db, target, profile_home, mark):
    from gateway.session_timeline_entries import build_timeline
    from storage_limits import resolved_max_resume_messages
    limit = resolved_max_resume_messages()
    state = _state(db, target, mark)
    rows, live_ids, whole = _read_display(db, target, limit)
    built = build_timeline(rows, live_ids, profile_home)
    timeline = _timeline(db, target, mark, state, built, limit)
    return timeline if whole else replace(timeline, base=None)


def _appended(base, mark):
    return base[0] == mark[0] and base[3] == mark[3] and mark[1] > base[1] and mark[2] > base[2]


def _extend(db, target, profile_home, prior, mark):
    from gateway.session_timeline_entries import extend_timeline
    base = prior.base if prior is not None else None
    restart = base.built.restart if base is not None else None
    if restart is None or not _appended(base.mark, mark) or not _within_resume_limit(db, target, base.limit):
        return None
    if db.transcript_cursor_state(SessionId(target), MessageId(base.mark[2]), list(mark[0])) != base.state:
        return None
    state = _state(db, target, mark)
    tail = db.display_tail(SessionId(target), MessageId(restart.row_id))
    built = None if tail is None else extend_timeline(base.built, *tail, profile_home)
    if built is None:
        return None
    return _timeline(db, target, mark, state, built, base.limit, kept=prior.sizes[:restart.position])


def load_timeline(profile_id, db, target, profile_home):
    mark = _mark(db, target)
    key = (str(profile_id), target)
    cached = _CACHE.get(key, _digest(mark))
    if cached is not None:
        return cached
    built = _extend(db, target, profile_home, _CACHE.latest(key), mark) or _build_full(db, target, profile_home, mark)
    _CACHE.put(key, built)
    return built


def encode_cursor(entry_id):
    return _CURSOR_TAG + base64.urlsafe_b64encode(entry_id.encode()).decode().rstrip('=')


def _decode_cursor(cursor):
    if not cursor.startswith(_CURSOR_TAG) or len(cursor) > _CURSOR_MAX_CHARS:
        raise RuntimeStoreError('invalid_params', field='before')
    body = cursor[len(_CURSOR_TAG):]
    try:
        return base64.b64decode(body + '=' * (-len(body) % 4), altchars=b'-_', validate=True).decode()
    except (binascii.Error, ValueError):
        raise RuntimeStoreError('invalid_params', field='before') from None


def page(built, before, limit):
    end = len(built.entries) if before is None else built.index.get(_decode_cursor(before))
    if end is None:
        raise RuntimeStoreError('cursor_stale', field='before',
                                detail='the cursor entry left the transcript (rewind or undo); reload the latest page')
    start, floor, total = end, max(0, end - limit), 0
    while start > floor and (total == 0 or total + built.sizes[start - 1] <= PAGE_BYTES):
        total += built.sizes[start - 1]
        start -= 1
    return {'entries': list(built.entries[start:end]),
            'older': encode_cursor(built.entries[start]['id']) if start else None,
            'revision': built.revision}


def _strict_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def valid_limit(limit):
    return _strict_int(limit) and 1 <= limit <= MAX_LIMIT


async def read_page(authority, ref, before, limit):
    from gateway.session_local_recovery import transcript_target
    target = transcript_target(authority, ref)
    read = partial(load_timeline, authority.profile_id, authority.persistence.messages, target, authority.profile_id)
    built = await asyncio.to_thread(authority.unless_deleted, ref, read)
    return page(built, before, limit)


async def timeline(connection, ref, params):
    before, limit = params.get('before'), params.get('limit', DEFAULT_LIMIT)
    if (set(params) - TIMELINE_FIELDS or not isinstance(ref.session_id, str) or not ref.session_id
            or not valid_limit(limit) or not (before is None or isinstance(before, str))):
        raise RuntimeStoreError('invalid_params')
    authorize(connection, ref, params, 'session:read')
    return await read_page(connection.authority, ref, before, limit)
