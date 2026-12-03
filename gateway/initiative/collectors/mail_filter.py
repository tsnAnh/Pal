from __future__ import annotations

import hashlib
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Protocol

from gateway.initiative.collectors._support import safe_text, signal_text
from gateway.initiative.signals import Signal

_AUTOMATED_LOCAL = re.compile(
    r"(?i)^(?:(?:[^@]*[-_.+])?(?:no|do[-_.]?not)[-_.]?reply|mailer[-_.]?daemon|postmaster|bounces?(?:[-+_.].*)?|"
    r"notifications?|alerts?|automated|system)(?:[-+_.].*)?$")
_SECURITY = re.compile(
    r"(?i)sign[- ]?in|log[- ]?in|new device|security alert|suspicious|unusual activity|"
    r"password (?:was )?(?:reset|changed)|2-step|two-factor|verify (?:it'?s )?you|account (?:locked|compromised)|"
    r"đăng nhập|bảo mật")
_OWN_LOGIN_STEP = re.compile(
    r"(?i)\b(?:verification|security|confirmation|authentication|access|one[- ]time|sign[- ]?in|log[- ]?in) (?:pass)?code\b|\b(?:otp|passcode)\b|"
    r"\b(?:secure|magic|sign[- ]?in|log[- ]?in) link\b|mã (?:xác (?:nhận|minh|thực)|đăng nhập|bảo mật|otp)")
_PAYMENT_OR_EXPIRY = re.compile(
    r"(?i)payment (?:failed|declined|unsuccessful|issue|problem|overdue|past due)|(?:failed|declined|unsuccessful) payment|"
    r"(?:payments?|account|payout) (?:is |are |was )?on hold|card (?:declined|expired|expiring|was declined)|billing (?:problem|issue)|invoice (?:overdue|past due)|"
    r"expir(?:es|ing|ed|ation)|subscription (?:ends|ending|cancell?ed|renew)|renewal|certificate|domain|"
    r"action (?:required|needed)|will be (?:deleted|suspended|closed|removed)|\b(?:suspended|rejected)\b|"
    r"issues? with your (?:submission|app|build|order|account)|ready for (?:sale|distribution)|review (?:is )?complete|"
    r"thanh toán|hết hạn|cần (?:xử lý|hành động)")
_CALENDAR_CHANGE = re.compile(
    r"(?i)^(?:updated )?invitation\b|\binvitation (?:updated|canceled|cancelled)\b|\b(?:event )?(?:canceled|cancelled|rescheduled|moved)\b")
_REPLY_TAIL = re.compile(r"(?s)\bOn [^\n]{5,120}? wrote:.*")
_QUOTE_LINE = re.compile(r"(?m)^\s*>.*$")
_SUBJECT_PREFIX = re.compile(r"(?i)^\s*(?:(?:re|fwd?|fw|aw|sv|tr)\s*:\s*)+")


@dataclass(frozen=True, slots=True)
class MailItem:
    source: str
    ref: str
    thread: str
    message_id: str
    sender_name: str
    sender_addr: str
    subject: str
    snippet: str
    at: float
    to_owner: bool = True
    cc_owner: bool = False
    from_owner: bool = False
    list_id: bool = False
    list_unsubscribe: bool = False
    bulk: bool = False
    bulk_category: bool = False
    github: bool = False
    link: str | None = None


@dataclass(frozen=True, slots=True)
class ThreadState:
    owner_wrote_before: bool = False
    owner_replied_after: bool = False


@dataclass(frozen=True, slots=True)
class Triage:
    urgent: bool
    thread: ThreadState


def normalized_subject(subject: str) -> str:
    return " ".join(_SUBJECT_PREFIX.sub("", subject).lower().split())


def strip_quoted(text: str) -> str:
    return _QUOTE_LINE.sub("", _REPLY_TAIL.sub("", text))


def _alert(item: MailItem) -> tuple[bool, bool]:
    haystack = f"{item.subject} {item.snippet}"
    security = bool(_SECURITY.search(haystack))
    return security or bool(_PAYMENT_OR_EXPIRY.search(haystack)) or bool(_CALENDAR_CHANGE.search(item.subject)), security


# a mailing list or unsubscribe header drops mail unless it shows an alert; a real List-Id always drops
def triage(item: MailItem, thread: Callable[[], ThreadState]) -> Triage | None:
    if item.from_owner or item.github or item.bulk_category or item.list_id:
        return None
    alert, security = _alert(item)
    automated = bool(_AUTOMATED_LOCAL.match(item.sender_addr.partition("@")[0]))
    # the code or link of a sign-in the owner is doing right now is of no use to them minutes later
    if automated and _OWN_LOGIN_STEP.search(item.subject):
        return None
    if (item.bulk or item.list_unsubscribe or automated) and not alert:
        return None
    state = thread()
    if state.owner_replied_after:
        return None
    direct = (item.to_owner or item.cc_owner) and not automated
    if not (alert or direct or state.owner_wrote_before):
        return None
    return Triage(urgent=security, thread=state)


_ID_LINE = {"gmail": "Gmail API message id (google-workspace, not himalaya): {}", "imap": "himalaya message id: {}"}


def mail_signal(item: MailItem, verdict: Triage) -> Signal:
    where = "directly to you" if item.to_owner else "copying you" if item.cc_owner else "not addressed to you"
    sender = f"{safe_text(item.sender_name, 60)} <{safe_text(item.sender_addr, 80)}>" if item.sender_name else safe_text(item.sender_addr, 80)
    thread_line = (
        "You wrote earlier in this thread and have not answered since."
        if verdict.thread.owner_wrote_before else "You have not replied.")
    text = signal_text((
        f"From: {sender}, {where}",
        f"Subject: {safe_text(item.subject, 120)}",
        f"Snippet: {safe_text(strip_quoted(item.snippet), 200)}" if item.snippet else "",
        thread_line,
        _ID_LINE[item.source].format(item.ref),
    ))
    return Signal(
        key=f"mail:{item.source}:{item.ref}:{_digest(item.message_id or item.ref)}",
        source="mail", story=f"mail:{item.thread}", text=text, at=item.at,
        urgent=verdict.urgent, trusted=False, link=item.link)


def _digest(value: str) -> str:
    return hashlib.sha1(value.encode("utf-8", "replace"), usedforsecurity=False).hexdigest()[:10]


def thread_key(subject: str) -> str:
    return "t" + _digest(normalized_subject(subject))


@dataclass(frozen=True, slots=True)
class Polled:
    items: tuple[MailItem, ...]
    cursor: dict[str, object]


class MailSource(Protocol):
    kind: str

    def baseline(self) -> dict[str, object]: ...

    def poll(self, cursor: Mapping[str, object], now: float) -> Polled: ...

    def thread(self, item: MailItem) -> ThreadState: ...

    def still_pending(self, ref: str, thread: str, since: float) -> bool: ...
