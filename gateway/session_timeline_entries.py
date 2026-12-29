import json
from collections import Counter
from dataclasses import dataclass, replace
from enum import Enum

from agent.interim_delivery import OWNER_TOOLS
from gateway import clarify_answer_message
from gateway.device_messages import APPROVAL_DENIED
from gateway.display_markers import owner_display_text
from gateway.proactive_scorecard.patterns import asks_owner
from gateway.response_filters import INTERNAL_NOTIFICATION_DISPLAY_KIND, PRODUCER_NOTICE_DISPLAY_KINDS
from session_rules.turns import flatten_message_text, user_originated_turn_view
from session_rules.welded_notes import with_welded_notes_resolved
from tools import mcp_action_gate, tainted_turn_gate
from tools.bot_dm_wire import ack_deliveries, split_sender_stamp

RENDERED_TOOLS = frozenset({'image_generate', *OWNER_TOOLS})
ROUTINE_TOOL = 'cronjob_manage'
_COPIED_KEYS = ('timestamp', 'row_id', 'display_kind', 'display_metadata', 'file_refs')
_NOTICE_PREFIXES = ('[IMPORTANT: Background process ', '[Background process ', '[ASYNC DELEGATION ')
_GATE_STATUSES = frozenset({'approval_required', 'blocked'})
_GATE_CODES = frozenset({
    'approval_required', APPROVAL_DENIED, mcp_action_gate.APPROVAL_UNAVAILABLE, mcp_action_gate.ACTION_DENIED,
    mcp_action_gate.ACTION_REFUSED, mcp_action_gate.APPROVAL_MISMATCH, mcp_action_gate.GATE_FAILED,
    tainted_turn_gate.OWNER_DENIED, tainted_turn_gate.GATE_FAILED, tainted_turn_gate.OWNER_UNREACHABLE,
})
_JOINED_LISTS = ('tools', 'file_refs')
_TEXT_PARTS = frozenset({'text', 'output_text'})


def _row_key(row, row_id):
    uid = row.get('message_uid')
    if isinstance(uid, str) and uid:
        return uid
    return f'r:{row_id}'


class _Units:
    def __init__(self, rows, live_ids):
        self.rows = {row['_row_id']: row for row in rows if row.get('_row_id') is not None}
        self.tool_rows = {(row.get('tool_call_id'), row.get('timestamp')): row
                          for row in rows if row.get('role') == 'tool'}
        self.live_ids = live_ids
        self.units = []
        self.turn = None
        self.callers = {}
        self.orphan_sources = {}
        self.drafts = {}

    def source_row_id(self, unit):
        return unit.get('row_id', self.orphan_sources.get(id(unit)))

    def _entry(self, message, role):
        row_id = message.get('row_id')
        entry = {'id': _row_key(self.rows.get(row_id, {}), row_id), 'role': role, 'text': message.get('text') or ''}
        entry.update((key, message[key]) for key in _COPIED_KEYS if message.get(key) is not None)
        if row_id is not None and row_id not in self.live_ids:
            entry['archived'] = True
        return entry

    def user(self, message):
        self.turn, self.callers = None, {}
        answered = clarify_answer_message.parse(message.get('text')) if _is_internal(message) else None
        self.units.append(self._entry(message, 'user') if answered is None else self._answer_card(message, answered))

    def _answer_card(self, message, answered):
        card = {**self._entry(message, 'assistant'), 'text': ''}
        for key in ('display_kind', 'display_metadata'):
            card.pop(key, None)
        card['tools'] = [{'call_id': answered.prompt_id, 'name': 'clarify',
                          'result': clarify_answer_message.clarify_result(answered)}]
        return card

    def assistant(self, message):
        unit = self._entry(message, 'assistant')
        reasoning = message.get('reasoning') or message.get('reasoning_content')
        if isinstance(reasoning, str) and reasoning:
            unit['reasoning'] = reasoning
        unit['tools'] = []
        calls = [call for call in self.rows.get(message.get('row_id'), {}).get('tool_calls') or ()
                 if isinstance(call, dict)]
        for call in calls:
            if call.get('id'):
                self.callers[call['id']] = unit
        if draft := '\n\n'.join(message.get('display_commentary') or ()):
            self.drafts[id(unit)] = draft
            if any((call.get('function') or {}).get('name') in OWNER_TOOLS for call in calls):
                self._show_draft(unit)
        self.turn = unit
        self.units.append(unit)

    def _show_draft(self, unit):
        if not unit['text'].strip():
            unit['text'] = self.drafts.get(id(unit), '')

    def tool(self, message):
        call_id = message.get('tool_call_id') or ''
        row = self.tool_rows.get((message.get('tool_call_id'), message.get('timestamp')), {})
        content = row.get('content')
        if call_id in self.callers and _reports_gate(content):
            self._show_draft(self.callers[call_id])
        if message.get('name') == 'clarify':
            content = _answered_before_queueing(content)
            if content is None:
                return
        unit = self.callers.get(call_id) or self.turn
        if unit is None:
            unit = {'id': _row_key(row, row.get('_row_id')), 'role': 'assistant', 'text': '', 'tools': []}
            if message.get('timestamp') is not None:
                unit['timestamp'] = message['timestamp']
            self.turn = unit
            self.units.append(unit)
            self.orphan_sources[id(unit)] = row.get('_row_id')
        name = message.get('name') or 'tool'
        tool = {'call_id': call_id, 'name': name}
        if message.get('context'):
            tool['context'] = message['context']
        if name in RENDERED_TOOLS:
            if message.get('args'):
                tool['args'] = message['args']
            tool['result'] = content
        if ack_deliveries(row.get('content')) and row.get('message_uid'):
            tool['uid'] = row['message_uid']
        if row.get('tool_name') == ROUTINE_TOOL and (offer_id := _offer_made(row.get('content'))):
            tool['offer_id'] = offer_id
        unit['tools'].append(tool)

    def system(self, message):
        return None


def _answered_before_queueing(content):
    """A queued clarify call's result without the questions still waiting for the owner (each comes back as its
    own answer later), or None when none was answered before it was queued. Any other result is returned as is."""
    try:
        result = json.loads(content)
    except (TypeError, ValueError):
        return content
    if not isinstance(result, dict) or result.get('outcome') != 'queued':
        return content
    kept = [entry for entry in result.get('responses') or () if isinstance(entry, dict)
            and entry.get('status') != 'unanswered']
    return json.dumps({**result, 'responses': kept}, ensure_ascii=False) if kept else None


def _is_internal(message):
    return message.get('display_kind') == INTERNAL_NOTIFICATION_DISPLAY_KIND


def _shows(entry):
    tools = entry.get('tools') or ()
    return entry['role'] == 'user' or bool(entry['text'].strip()) or any(t['name'] in RENDERED_TOOLS for t in tools)


def _anchors_card(entry):
    return any('uid' in tool or 'offer_id' in tool for tool in entry.get('tools') or ())


def _paints(entry):
    return _shows(entry) or _anchors_card(entry)


def _carry_anchors(units):
    carried, held = [], []
    for unit in units:
        if not _shows(unit):
            (held if _anchors_card(unit) else carried).append(unit)
            continue
        if unit['role'] == 'assistant' and held:
            unit['tools'] = [*(tool for sent in held for tool in sent['tools']), *unit.get('tools', ())]
        else:
            carried += held
        held = []
        carried.append(unit)
    return carried + held


def _finished(entry):
    if not entry.get('tools'):
        entry.pop('tools', None)
    return entry


def _unique(entries):
    seen = Counter()
    for entry in entries:
        repeat = seen[entry['id']]
        seen[entry['id']] += 1
        if repeat:
            entry['id'] = f"{entry['id']}#{repeat}"
    return entries


class Opener(Enum):
    OPENING = 'opening'
    OWNER = 'owner'
    NOTICE = 'notice'
    OTHER = 'other'


@dataclass(frozen=True, slots=True)
class _Turn:
    opener: Opener
    needs_owner: bool
    last_reply_row: int | None
    last_reply_calls_tools: bool


@dataclass(frozen=True, slots=True)
class _Reply:
    entry: dict
    source_row: int | None
    turn: int | None
    joinable: bool


@dataclass(frozen=True, slots=True)
class _Head:
    position: int
    reply: _Reply


def opener_of(row):
    from gateway.session_controls import model_only
    kind = row.get('display_kind')
    if kind in PRODUCER_NOTICE_DISPLAY_KINDS or (
            kind == INTERNAL_NOTIFICATION_DISPLAY_KIND
            and flatten_message_text(row.get('content')).startswith(_NOTICE_PREFIXES)):
        return Opener.NOTICE
    typed = None if model_only(row) else user_originated_turn_view(row)
    if typed is None:
        return Opener.OTHER
    content = typed.get('content')
    words = flatten_message_text(content) or ('[attachment]' if content else '')
    shown = owner_display_text('user', words)
    return Opener.OWNER if shown is not None and split_sender_stamp(shown) is None else Opener.OTHER


def _leading_object(content):
    if not isinstance(content, str):
        return {}
    try:
        result, _ = json.JSONDecoder().raw_decode(content.lstrip())
    except ValueError:
        return {}
    return result if isinstance(result, dict) else {}


def _offer_made(content):
    result = _leading_object(content)
    return result.get('offer_id') if result.get('offered') is True else None


def _reports_gate(content):
    result = _leading_object(content)
    status, code, error = (result.get(key) for key in ('status', 'code', 'error'))
    return ((isinstance(status, str) and status in _GATE_STATUSES)
            or (isinstance(code, str) and code in _GATE_CODES)
            or (isinstance(error, str) and error.startswith('BLOCKED')))


def _row_needs_owner(row):
    if row.get('role') == 'tool':
        return row.get('tool_name') in OWNER_TOOLS or _reports_gate(row.get('content'))
    return any((call.get('function') or {}).get('name') in OWNER_TOOLS
               for call in row.get('tool_calls') or () if isinstance(call, dict))


def _turn(opener, rows):
    last = next((row for row in reversed(rows) if row.get('role') == 'assistant'), {})
    return _Turn(opener, any(map(_row_needs_owner, rows)), last.get('_row_id'), bool(last.get('tool_calls')))


def _turn_marks(rows):
    openers, members, turn_of, starts = [Opener.OPENING], [[]], {}, [0]
    for index, row in enumerate(rows):
        if row.get('role') == 'user':
            openers.append(opener_of(row))
            members.append([])
            starts.append(index)
        members[-1].append(row)
        if row.get('_row_id') is not None:
            turn_of[row['_row_id']] = len(members) - 1
    return tuple(map(_turn, openers, members)), turn_of, starts


def _reply(entry, source_row, rows_by_id, turns, turn_of):
    turn = turn_of.get(source_row)
    row = rows_by_id.get(source_row, {})
    joinable = (turn is not None and not turns[turn].needs_owner and not entry.get('display_kind')
                and not row.get('display_kind')
                and not asks_owner(entry['text']))
    return _Reply(entry, source_row, turn, joinable)


def _settled(reply, turns):
    if reply.turn == 0 or reply.turn != len(turns) - 1:
        return True
    turn = turns[reply.turn]
    return reply.source_row == turn.last_reply_row and not turn.last_reply_calls_tools


def _continues(head, reply, turns):
    return (head.joinable and reply.joinable
            and head.entry.get('archived') == reply.entry.get('archived')
            and head.turn == reply.turn
            and _settled(reply, turns))


def _reply_rows(entry):
    if 'row_ids' in entry:
        return entry['row_ids']
    return [entry['row_id']] if entry.get('row_id') is not None and entry['text'].strip() else []


def _absorb(earlier, entry):
    folded = dict(entry)
    if rows := [*_reply_rows(earlier), *_reply_rows(entry)]:
        folded['row_ids'] = rows
    if not entry.get('text', '').strip() and earlier.get('text'):
        folded['text'] = earlier['text']
    if reasoning := [part for part in (earlier.get('reasoning'), entry.get('reasoning')) if part]:
        folded['reasoning'] = '\n\n'.join(reasoning)
    for key in _JOINED_LISTS:
        if items := [*earlier.get(key, ()), *entry.get(key, ())]:
            folded[key] = items
    return folded


def _spaced_parts(row):
    content = row.get('content')
    if row.get('role') != 'assistant' or not isinstance(content, list) or not all(
            isinstance(part, dict) and part.get('type') in _TEXT_PARTS and isinstance(part.get('text'), str)
            for part in content):
        return row
    return {**row, 'content': '\n\n'.join(words for part in content if (words := part['text'].strip('\n')))}


@dataclass(frozen=True, slots=True)
class _Projection:
    painted: list
    raw_ids: tuple
    messages: list


def _projected(rows, live_ids, profile_home):
    from gateway.session_controls import visible_projection
    rows = with_welded_notes_resolved(rows)
    units = _Units(rows, live_ids)
    messages = visible_projection(rows, profile_home)
    for message in messages:
        getattr(units, message['role'])(message)
    painted = [(units.source_row_id(unit), _finished(unit)) for unit in _carry_anchors(units.units) if _paints(unit)]
    raw_ids = tuple(entry['id'] for _, entry in painted)
    _unique([entry for _, entry in painted])
    return _Projection(painted, raw_ids, messages)


def reply_entries(rows, live_ids, profile_home):
    return [entry for _, entry in _projected(rows, live_ids, profile_home).painted]


@dataclass(frozen=True, slots=True)
class Restart:
    row_id: int
    uid: str | None
    position: int
    painted: int
    after_reply: bool | None


@dataclass(frozen=True, slots=True)
class Built:
    entries: tuple
    raw_ids: tuple
    paths: int
    restart: Restart | None


def _ends_reply(row):
    return row.get('role') == 'assistant' and bool(row.get('content') or row.get('tool_calls'))


def _restart_turn(turns, starts, rows, shown):
    return next((n for n in range(len(turns) - 1, 0, -1)
                 if turns[n].opener is not Opener.NOTICE and rows[starts[n]].get('_row_id') is not None
                 and rows[starts[n]]['_row_id'] in shown), None)


def _join(items, turns):
    entries, head, marks = [], None, []
    for item in items:
        marks.append(len(entries))
        if not isinstance(item, _Reply):
            entries.append(item)
        elif head is not None and _continues(head.reply, item, turns):
            entries[head.position] = _absorb(entries[head.position], item.entry)
            head = _Head(head.position, replace(item, entry=entries[head.position]))
        else:
            head = _Head(len(entries), item)
            entries.append(item.entry)
    return entries, [*marks, len(entries)]


def build_timeline(rows, live_ids, profile_home):
    from tui_gateway.workspace_files import file_ref_candidates
    originals = rows
    rows = [_spaced_parts(row) for row in rows]
    turns, turn_of, starts = _turn_marks(rows)
    rows_by_id = {row['_row_id']: row for row in rows if row.get('_row_id') is not None}
    projection = _projected(rows, live_ids, profile_home)
    items, item_turns, turn = [], [], 0
    for source, entry in projection.painted:
        turn = turn_of.get(source, turn)
        item_turns.append(turn)
        items.append(_reply(entry, source, rows_by_id, turns, turn_of) if entry['role'] == 'assistant' else entry)
    entries, marks = _join(items, turns)
    restart = None
    users = {source for source, entry in projection.painted if entry['role'] == 'user'}
    if (root := _restart_turn(turns, starts, rows, users)) is not None:
        first = next((n for n, at in enumerate(item_turns) if at >= root), len(items))
        restart = Restart(rows[starts[root]]['_row_id'], rows[starts[root]].get('message_uid'), marks[first], first,
                          _ends_reply(originals[starts[root] - 1]) if starts[root] else None)
    return Built(tuple(entries), projection.raw_ids, file_ref_candidates(projection.messages, profile_home), restart)


def extend_timeline(held, rows, live_ids, profile_home):
    from tui_gateway.workspace_files import PATH_CHECK_BUDGET
    mark = held.restart
    if (mark is None or mark.after_reply is False or not mark.uid or not rows
            or (rows[0].get('_row_id'), rows[0].get('message_uid')) != (mark.row_id, mark.uid)):
        return None
    if not _pairs_inside(rows):
        return None
    tail = build_timeline(rows, live_ids, profile_home)
    if (tail.restart is None or held.paths + tail.paths > PATH_CHECK_BUDGET
            or not set(held.raw_ids[:mark.painted]).isdisjoint(tail.raw_ids)):
        return None
    again = tail.restart
    restart = Restart(again.row_id, again.uid, mark.position + again.position, mark.painted + again.painted,
                      mark.after_reply if again.row_id == mark.row_id else again.after_reply)
    return Built(held.entries[:mark.position] + tail.entries, held.raw_ids[:mark.painted] + tail.raw_ids,
                 held.paths + tail.paths, restart)


def _pairs_inside(rows):
    called = set()
    for row in rows:
        if row.get('role') == 'assistant':
            called.update(call['id'] for call in row.get('tool_calls') or () if isinstance(call, dict) and call.get('id'))
        elif row.get('role') == 'tool' and row.get('tool_call_id') and row['tool_call_id'] not in called:
            return False
    return True


def timeline_entries(rows, live_ids, profile_home):
    return list(build_timeline(rows, live_ids, profile_home).entries)
