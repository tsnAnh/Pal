"""Gateway auto-load skill scaffold: recognising the payload a channel-bound skill prepends to a new session's first turn and recovering the user's typed text."""

from __future__ import annotations

import re
import threading
from collections import OrderedDict
from typing import Optional


# Gateway auto-load scaffold (gateway/run_turn.py ``_hmwa_auto_load_skills``): a channel-bound
# skill prepended to the user's text on a NEW session. Unlike the invocation scaffolds above it
# carries no instruction marker — the user's text simply follows the payload blocks — so the
# describer strips the header + body and renders the typed request (session previews, titles).
_AUTO_LOAD_PREFIX = '[IMPORTANT: The "'
_AUTO_LOAD_SUFFIX_RE = re.compile(r'" skill is auto-loaded\. Follow its instructions for this session\.\]')
# Closing sentence of the skill-directory footer note (see _SKILL_DIR_NOTE in this module):
# the last thing in every built payload, so it marks where an auto-load payload ends and the
# next payload or the user's typed text begins.
_SKILL_DIR_NOTE_END = "then run them with the terminal tool using the absolute path."
_AUTO_LOAD_HEADER_RE = re.compile(re.escape(_AUTO_LOAD_PREFIX) + r'([^"]*)' + _AUTO_LOAD_SUFFIX_RE.pattern)


def _describe_auto_loaded_skill_turn(content: str) -> Optional[str]:
    """``[IMPORTANT: The "X" skill is auto-loaded. …]`` + payload(s) + typed text
    -> the typed text.

    ``_hmwa_auto_load_skills`` builds each payload with ``_build_skill_message``
    (activation header, body, then the skill-directory footer note) and appends the
    user's text as the final block. The footer's closing sentence is the reliable
    payload-end marker: the user's text is what follows the LAST footer. A header
    quoted inside a body (a skill embedding the scaffold in an example) carries no
    footer, so it cannot end the payload early. ``/<skill>`` renders when no user
    text follows, matching the single-skill describer's bare-invocation shape."""
    if not content.startswith(_AUTO_LOAD_PREFIX):
        return None
    name_match = re.match(re.escape(_AUTO_LOAD_PREFIX) + r'([^"]*)"', content)
    name = name_match.group(1) if name_match else ""
    tail = _auto_load_typed_text(content)
    if not tail:
        return f"/{name}" if name else None
    return " ".join(tail.split())


_AUTO_LOAD_SCAFFOLDS: OrderedDict[str, None] = OrderedDict()
_AUTO_LOAD_SCAFFOLDS_MAX = 32
_AUTO_LOAD_SCAFFOLDS_LOCK = threading.Lock()


def register_auto_load_scaffold(scaffold: str) -> None:
    """Record the exact payload text the gateway prepended to a turn's typed text, so the
    boundary is known rather than guessed from prose the user may also have typed or pasted."""
    if not scaffold:
        return
    with _AUTO_LOAD_SCAFFOLDS_LOCK:
        _AUTO_LOAD_SCAFFOLDS[scaffold] = None
        _AUTO_LOAD_SCAFFOLDS.move_to_end(scaffold)
        while len(_AUTO_LOAD_SCAFFOLDS) > _AUTO_LOAD_SCAFFOLDS_MAX:
            _AUTO_LOAD_SCAFFOLDS.popitem(last=False)


def _registered_auto_load_tail(content: str) -> Optional[str]:
    """Text after the longest registered scaffold *content* starts with; None on a miss."""
    with _AUTO_LOAD_SCAFFOLDS_LOCK:
        best = max((s for s in _AUTO_LOAD_SCAFFOLDS if content.startswith(s)), key=len, default=None)
    return None if best is None else content[len(best):]


def _auto_load_typed_text(content: str) -> str:
    """The user's text after the auto-load payloads of a turn, stripped (``""`` when none).
    The boundary the gateway registered wins; a turn built in another process (an old session
    row) falls back to the FINAL payload footer, which ends with this exact sentence
    (_build_skill_message)."""
    registered = _registered_auto_load_tail(content)
    if registered is not None:
        return registered.strip()
    footer_end = content.rfind(_SKILL_DIR_NOTE_END)
    if footer_end == -1:
        return ""
    tail = content[footer_end + len(_SKILL_DIR_NOTE_END):].lstrip()
    while block_end := next((end for start, end in _TRAILING_BLOCK_ENDS if tail.startswith(start)), None):
        cut = tail.find(block_end)
        tail = tail[cut + len(block_end):].lstrip() if cut >= 0 else ""
    return tail.strip()


# Closing text of the optional blocks _build_skill_message appends after the directory note; the
# auto-load describer skips them so they are never read as the user's typed request.
_SUPPORTING_FILES_END = "/scripts/foo.js`)."
_TRAILING_BLOCK_ENDS = (("[Skill config (", "\n]"), ("[Skill setup note: ", "]\n\n"),
                        ("[This skill has supporting files", _SUPPORTING_FILES_END))
