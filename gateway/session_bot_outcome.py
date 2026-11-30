"""What a teammate's finished turn tells the ``message_agent`` sender that asked it something.

Forgotten reply: the single-reply protocol makes the teammate's final response the reply. A model that ends its
turn with a silence marker or nothing, after it wrote its answer beside a tool call or tried to
send it back through ``message_agent`` (refused: the final response is the reply), would leave the
sender with an empty receipt. Its last visible words that turn are relayed instead, once, marked
so the sender knows they were not a final answer. A notify-only request (``[no reply needed]``)
never gets one: silence is its expected outcome.
"""
import asyncio
import hashlib
import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path

from gateway.session_bot_mailbox import track_receipt_task
from tools.bot_dm_language import is_english, needs_translation, to_english, untranslated

logger = logging.getLogger(__name__)

TRANSLATIONS_KEPT = 200

FORGOTTEN_REPLY_PREFIX = '[no final reply; their last message this turn:] '


# A turn its own gateway's stop or restart interrupted settles ``interrupted`` and is never re-run: for
# the sender that is a dead request, not a cancel it asked for.
OWNER_STOPPED_ERROR = ('its gateway stopped or restarted mid-turn, so the turn was interrupted and is not '
                       'run again (some steps may already have run)')


def owner_stopped(result):
    """True for a turn result its own gateway's stop or restart interrupted (``gateway/run.py`` reasons)."""
    from gateway.run import _INTERRUPT_REASON_GATEWAY_RESTART, _INTERRUPT_REASON_GATEWAY_SHUTDOWN
    return result.get('interrupt_message') in (_INTERRUPT_REASON_GATEWAY_RESTART, _INTERRUPT_REASON_GATEWAY_SHUTDOWN)


def forgotten_reply(authority, admission_id, record):
    """The marked fallback reply for ``record``'s settled-but-empty admission, or None."""
    from tools.bot_mode_probe import NO_REPLY_MARKER
    author = record.get('author') or {}
    if not author.get('is_bot') or NO_REPLY_MARKER in (record.get('message') or ''):
        return None
    from gateway.session_persistence import authority_persistence
    from gateway.session_results import admission_result
    saved = (admission_result(authority_persistence(authority), admission_id) or {}).get('result') or {}
    text = _last_words(saved.get('messages') or [], str(author.get('name') or '').lower())
    return FORGOTTEN_REPLY_PREFIX + text if text else None


def _last_words(messages, sender):
    from gateway.response_filters import is_intentional_silence_response
    for message in reversed(messages):
        if not isinstance(message, dict) or message.get('role') != 'assistant':
            continue
        for call in reversed(message.get('tool_calls') or []):
            text = _reply_attempt(call, sender)
            if text:
                return text
        content = message.get('content')
        if (isinstance(content, str) and content.strip() and not is_intentional_silence_response(content)
                and not _owner_addressed(content.strip().partition('\n')[0])):
            return content.strip()
    return None


def _reply_attempt(call, sender):
    """The body of a ``message_agent`` call this turn made back to its own sender."""
    function = (call or {}).get('function') or {} if isinstance(call, dict) else {}
    if function.get('name') != 'message_agent':
        return None
    try:
        args = json.loads(function.get('arguments') or '{}')
    except ValueError:
        return None
    if not isinstance(args, dict) or str(args.get('target') or '').strip().lstrip('@').lower() != sender:
        return None
    return str(args.get('message') or '').strip() or None


_VIETNAMESE_LETTER = re.compile(r"[ăâêôơưđĂÂÊÔƠƯĐ\u1ea0-\u1ef9]")
_HONORIFIC_ADDRESS = re.compile(r"^\W*(?:Anh|Chị|Chi|Sếp|Boss)\s+[A-ZĐ]\w*")


def _owner_addressed(line):
    """A first line no English-only bot reply contains: Vietnamese letters, any other non-Latin
    script, or an honorific plus a name."""
    return bool(_VIETNAMESE_LETTER.search(line) or _HONORIFIC_ADDRESS.match(line)
                or any(ch.isalpha() and ord(ch) >= 0x250 and not 0x1e00 <= ord(ch) <= 0x1eff for ch in line))


def _drop_first_line(text):
    head, _, rest = text.partition('\n')
    return head, rest.strip()


def sender_reply(authority, admission_id, reply):
    """What the sender bot receives of ``reply`` (the turn's final response). The first text of a
    bot-origin turn is a line for the owner; with a tool call after it that line is an earlier
    message and the final response is clean, but a turn with no tool call is one message and its
    first line is that owner line. It stays in the owner's transcript and leaves the payload.
    Text further down is never rewritten."""
    from gateway.session_persistence import authority_persistence
    from gateway.session_results import admission_result
    saved = (admission_result(authority_persistence(authority), admission_id) or {}).get('result') or {}
    assistant = [m for m in saved.get('messages') or [] if isinstance(m, dict) and m.get('role') == 'assistant']
    single = (len(assistant) == 1 and not assistant[0].get('tool_calls')
              and str(assistant[0].get('content') or '').strip() == reply.strip())
    if single:
        _, rest = _drop_first_line(reply.strip())
        if rest:
            reply = rest
    head, rest = _drop_first_line(reply.strip())
    if _owner_addressed(head) and is_english(rest or head).ok:
        return rest
    return reply


def settled_outcome(authority, admission_id, record, reply):
    from tools.bot_dm_wire import is_reply_wake
    author = record.get('author') or {}
    for_a_bot = bool(author.get('is_bot')) and not is_reply_wake(author)
    if for_a_bot and reply:
        reply = sender_reply(authority, admission_id, reply)
    reply = reply or forgotten_reply(authority, admission_id, record) or ''
    if for_a_bot and reply:
        reply = english_reply(authority, record, reply)
    return ('claimed', '') if reply is None else ('settled', reply)


@dataclass(frozen=True)
class _Translating:
    translation: asyncio.Task
    publication: asyncio.Task


def english_reply(authority, record, reply):
    if not needs_translation(reply):
        return reply
    digest = hashlib.sha256(reply.encode('utf-8', 'surrogatepass')).hexdigest()
    if record.get('reply_source') == digest and record.get('reply'):
        return record['reply']
    translation = _translation(authority, record, reply, digest)
    if not translation.done():
        return None
    # Written onto the record: the receipt file then answers later readers with no second model call.
    record.update(reply=translation.result().text, reply_source=digest)
    return record['reply']


def pending_publication(authority, delivery_id):
    for (key, _digest), entry in getattr(authority, '_bot_reply_translations', {}).items():
        if key == delivery_id and not entry.publication.done():
            return entry.publication
    return None


def _translation(authority, record, reply, digest):
    entries = getattr(authority, '_bot_reply_translations', None)
    if entries is None:
        entries = authority._bot_reply_translations = {}
    key = (record['delivery_id'], digest)
    entry = entries.get(key)
    if entry is None or entry.translation.cancelled():
        translation = asyncio.create_task(asyncio.to_thread(_translate_for_sender, dict(record), reply, digest))
        track_receipt_task(authority, translation)
    elif not entry.translation.done() and entry.publication.done():
        translation = entry.translation
    else:
        return entry.translation
    publication = asyncio.create_task(_publish(authority, translation, record['profile_home'], key[0]))
    track_receipt_task(authority, publication)
    entries[key] = _Translating(translation, publication)
    finished = [k for k, v in entries.items() if v.translation.done() and v.publication.done()]
    for stale in finished[:max(0, len(entries) - TRANSLATIONS_KEPT)]:
        del entries[stale]
    return translation


def _translate_for_sender(record, reply, digest):
    try:
        from gateway.run import _profile_runtime_scope
        from gateway.session_authorities import served_profile_name
        home = Path(record['profile_home'])
        with _profile_runtime_scope(home):
            return to_english(reply, kind='reply', home=home, sender=served_profile_name(home),
                              recipient=str(record['author'].get('name') or ''),
                              key=f"{record['delivery_id']}:{digest[:16]}")
    except Exception as exc:  # health: allow BLE001 -- the sender still gets the original reply
        logger.warning('Bot delivery %s reply not translated: %s', record['delivery_id'], type(exc).__name__)
        return untranslated(reply)


async def _publish(authority, translation, home, delivery_id):
    from gateway.session_bot import refresh_receipt
    await asyncio.wait([translation])
    await refresh_receipt(authority, Path(home), delivery_id)
