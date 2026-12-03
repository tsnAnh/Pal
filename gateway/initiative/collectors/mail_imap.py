from __future__ import annotations

import html
import json
import re
import shutil
import tomllib
from collections.abc import Mapping
from datetime import datetime
from email import policy
from email.errors import MessageError
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import getaddresses, parseaddr, parsedate_to_datetime
from pathlib import Path
from typing import Any

from gateway.initiative.collectors._support import CollectorError, CliRunner, Deadline, child_env, run_cli
from gateway.initiative.collectors.mail_filter import MailItem, Polled, ThreadState, strip_quoted, thread_key

MAX_FETCH = 30
INBOX_WINDOW = 100
SENT_WINDOW = 100
RAW_LIMIT = 512 * 1024
GIVE_UP_AFTER = 3
MIN_FETCH_SECONDS = 1.0
_MALFORMED = (LookupError, ValueError, UnicodeError, MessageError)
_HTML_BLOCKS = re.compile(r"(?is)<(?:style|script|head)\b.*?</(?:style|script|head)>")
_TAGS = re.compile(r"(?s)<[^>]*>")


def config_path(home: Path) -> Path | None:
    from agent.secret_scope import build_profile_secret_scope
    from hermes_constants import get_real_home

    explicit = build_profile_secret_scope(Path(home)).get("HIMALAYA_CONFIG")
    path = Path(explicit) if explicit else Path(get_real_home()) / ".config" / "himalaya" / "config.toml"
    return path if path.is_file() else None


def himalaya_ready(home: Path) -> bool:
    return config_path(home) is not None and shutil.which("himalaya") is not None


def owner_address(path: Path | None) -> str:
    try:
        accounts = tomllib.loads(path.read_text(encoding="utf-8-sig")).get("accounts", {}) if path else {}
    except (OSError, ValueError):
        return ""
    entries = [a for a in accounts.values() if isinstance(a, dict)]
    chosen = next((a for a in entries if a.get("default") is True), entries[0] if len(entries) == 1 else {})
    return str(chosen.get("email", "")).strip().lower()


class ImapSource:
    kind = "imap"

    def __init__(self, home: Path, deadline: Deadline, runner: CliRunner = run_cli) -> None:
        self._deadline = deadline
        self._run = runner
        self._env = child_env(home, ("HIMALAYA_PASSWORD", "HIMALAYA_CONFIG"))
        self._owner = owner_address(config_path(home))
        self._sent: list[tuple[str, float]] | None = None

    def baseline(self) -> dict[str, object]:
        uids = [uid for uid, _ in self._envelopes(INBOX_WINDOW)]
        return {"backend": self.kind, "uid": max(uids, default=0), "stuck": None}

    def poll(self, cursor: Mapping[str, object], now: float) -> Polled:
        seen = int(cursor.get("uid", 0))  # type: ignore[call-overload]
        uids = sorted(uid for uid, _ in self._envelopes(INBOX_WINDOW))
        if uids and uids[-1] < seen:
            return Polled((), {"backend": self.kind, "uid": uids[-1], "stuck": None})
        stuck = cursor.get("stuck") if isinstance(cursor.get("stuck"), dict) else {}
        items: list[MailItem] = []
        last = seen
        for uid in [u for u in uids if u > seen][:MAX_FETCH]:
            if self._deadline.remaining() < MIN_FETCH_SECONDS:
                break
            try:
                item = self._item(uid, now)
            except CollectorError:
                strikes = int(stuck["n"]) + 1 if stuck.get("uid") == uid else 1
                if strikes < GIVE_UP_AFTER:
                    return Polled(tuple(items), {"backend": self.kind, "uid": last, "stuck": {"uid": uid, "n": strikes}})
                stuck = {}
            else:
                items.append(item)
            last = uid
        return Polled(tuple(items), {"backend": self.kind, "uid": last, "stuck": None})

    def thread(self, item: MailItem) -> ThreadState:
        try:
            sent = self._sent_subjects()
        except CollectorError:
            return ThreadState()
        times = [t for key, t in sent if key == item.thread]
        return ThreadState(any(t < item.at for t in times), any(t > item.at for t in times))

    def still_pending(self, ref: str, thread: str, since: float) -> bool:
        uids = [uid for uid, _ in self._envelopes(INBOX_WINDOW)]
        older_than_window = len(uids) >= INBOX_WINDOW and int(ref) < min(uids)
        if int(ref) not in uids and not older_than_window:
            return False
        return not any(key == thread and t > since for key, t in self._sent_subjects())

    # `message read --raw` leaves flags alone; `--seen` would mark the mail read
    def _himalaya(self, *args: str, raw: bool = False) -> bytes:
        return self._run(["himalaya", *(() if raw else ("--json",)), *args], env=self._env, deadline=self._deadline,
                         max_bytes=RAW_LIMIT if raw else 1024 * 1024)

    def _envelopes(self, size: int, mailbox: str | None = None) -> list[tuple[int, dict[str, Any]]]:
        scope = ("--mailbox", mailbox) if mailbox else ()
        out = self._himalaya("envelope", "list", *scope, "--page-size", str(size))
        try:
            rows = json.loads(out or b"[]")
        except ValueError:
            raise CollectorError("himalaya answered with something other than a list") from None
        if not isinstance(rows, list) or any(not isinstance(r, dict) for r in rows):
            raise CollectorError("himalaya answered with something other than a list")
        parsed = [(int(str(r["id"])), r) for r in rows if str(r.get("id", "")).isdigit()]
        if rows and not parsed:
            raise CollectorError("himalaya envelopes carry no numeric id")
        return parsed

    def _sent_subjects(self) -> list[tuple[str, float]]:
        if self._sent is None:
            self._sent = [(thread_key(str(row.get("subject", ""))), when)
                          for _, row in self._envelopes(SENT_WINDOW, "sent") if (when := _timestamp(row.get("date"))) is not None]
        return self._sent

    def _item(self, uid: int, now: float) -> MailItem:
        raw = self._himalaya("message", "read", "--raw", str(uid), raw=True)
        return item_from_raw(raw, str(uid), self._owner, now)


def item_from_raw(raw: bytes, ref: str, owner: str, now: float) -> MailItem:
    msg = BytesParser(policy=policy.default).parsebytes(raw)

    def header(name: str) -> str:
        try:
            return str(msg.get(name, "") or "")
        except _MALFORMED:
            return ""

    name, addr = parseaddr(header("From"))
    to = {a.lower() for _, a in getaddresses([header("To")])}
    cc = {a.lower() for _, a in getaddresses([header("Cc")])}
    subject = header("Subject")
    sender = addr.lower()
    auto = header("Auto-Submitted").strip().lower() not in ("", "no")
    return MailItem(
        source="imap", ref=ref, thread=thread_key(subject), message_id=header("Message-ID"),
        sender_name=name, sender_addr=sender, subject=subject, snippet=strip_quoted(_body_text(msg))[:2000],
        at=min(_timestamp(header("Date")) or now, now),
        to_owner=not owner or owner in to, cc_owner=bool(owner) and owner in cc, from_owner=bool(owner) and sender == owner,
        list_id=bool(header("List-Id")), list_unsubscribe=bool(header("List-Unsubscribe")),
        bulk=header("Precedence").strip().lower() in ("bulk", "list", "junk") or auto,
        github=bool(header("X-GitHub-Reason")) or sender.endswith("@github.com"))


def _body_text(msg: EmailMessage) -> str:
    try:
        part = msg.get_body(preferencelist=("plain", "html"))
        text = part.get_content() if part is not None else ""
        is_html = part is not None and part.get_content_type() == "text/html"
    except _MALFORMED:
        return ""
    text = str(text)[:64 * 1024]
    return html.unescape(_TAGS.sub(" ", _HTML_BLOCKS.sub(" ", text))) if is_html else text


def _timestamp(value: object) -> float | None:
    text = str(value or "").strip()
    if not text:
        return None
    for parse in (parsedate_to_datetime, datetime.fromisoformat):
        try:
            when = parse(text)
        except (TypeError, ValueError, IndexError):
            continue
        return when.timestamp() if when.tzinfo else when.astimezone().timestamp()
    return None
