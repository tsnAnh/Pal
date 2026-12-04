from __future__ import annotations

import html
from collections.abc import Mapping
from email.utils import getaddresses, parseaddr
from typing import Any

from gateway.initiative.collectors._google import GoogleApi
from gateway.initiative.collectors._support import CollectorError
from gateway.initiative.collectors.mail_filter import MailItem, Polled, ThreadState

_API = "https://gmail.googleapis.com/gmail/v1/users/me"
_BULK_CATEGORIES = frozenset({"CATEGORY_PROMOTIONS", "CATEGORY_SOCIAL", "CATEGORY_FORUMS"})
_HEADERS = ("From", "To", "Cc", "Subject", "Message-ID", "List-Id", "List-Unsubscribe", "Precedence",
            "Auto-Submitted", "X-GitHub-Reason")
MAX_FETCH = 30
THREAD_RESERVE_SECONDS = 6.0  # every mail read here may need one more request for its thread in the same pass
MAX_PENDING = 100
_HISTORY_PAGES = 5


class GmailSource:
    kind = "gmail"

    def __init__(self, api: GoogleApi) -> None:
        self._api = api

    def baseline(self) -> dict[str, object]:
        profile = self._api.get(f"{_API}/profile")
        return {"backend": self.kind, "history": str(profile["historyId"]),
                "owner": str(profile.get("emailAddress", "")).lower(), "pending": []}

    def poll(self, cursor: Mapping[str, object], now: float) -> Polled:
        owner = str(cursor.get("owner", ""))
        history, added = self._added_since(str(cursor["history"]))
        if history is None:
            return Polled((), self.baseline())
        queue = _bounded_union([str(i) for i in cursor.get("pending", ())], added)  # type: ignore[union-attr]
        items: list[MailItem] = []
        done = 0
        for message_id in queue[:MAX_FETCH]:
            if done and self._api.remaining() < THREAD_RESERVE_SECONDS:
                break
            try:
                item = self._item(message_id, owner)
            except CollectorError:
                if done == 0:
                    raise
                break
            done += 1
            if item is not None:
                items.append(item)
        return Polled(tuple(items), {"backend": self.kind, "history": history, "owner": owner, "pending": queue[done:]})

    def thread(self, item: MailItem) -> ThreadState:
        return self._thread_state(item.thread, item.at)

    def still_pending(self, ref: str, thread: str, since: float) -> bool:
        message = self._api.get(f"{_API}/messages/{ref}", {"format": "minimal"}, missing=None)
        if message is None or "INBOX" not in message.get("labelIds", ()):
            return False
        return not self._thread_state(thread, since).owner_replied_after

    def _thread_state(self, thread: str, since: float) -> ThreadState:
        data = self._api.get(f"{_API}/threads/{thread}", {"format": "minimal"}, missing={})
        sent = [int(m.get("internalDate", 0)) / 1000 for m in data.get("messages", ()) if "SENT" in m.get("labelIds", ())]
        return ThreadState(any(t < since for t in sent), any(t > since for t in sent))

    def _added_since(self, start: str) -> tuple[str | None, list[str]]:
        added: list[str] = []
        history, token = start, None
        for _ in range(_HISTORY_PAGES):
            params: dict[str, Any] = {"startHistoryId": start, "historyTypes": "messageAdded", "labelId": "INBOX",
                                      "maxResults": 100}
            if token:
                params["pageToken"] = token
            page = self._api.get(f"{_API}/history", params, missing=None)
            if page is None:
                return None, []
            for record in page.get("history", ()):
                added += [m["message"]["id"] for m in record.get("messagesAdded", ()) if "INBOX" in m["message"].get("labelIds", ())]
            history = str(page.get("historyId", history))
            token = page.get("nextPageToken")
            if not token:
                break
        return history, added

    def _item(self, message_id: str, owner: str) -> MailItem | None:
        message = self._api.get(f"{_API}/messages/{message_id}", {"format": "metadata", "metadataHeaders": list(_HEADERS)}, missing=None)
        if message is None or "INBOX" not in message.get("labelIds", ()):
            return None
        return item_from_message(message, owner)


def item_from_message(message: Mapping[str, Any], owner: str) -> MailItem:
    headers = {str(h.get("name", "")).lower(): str(h.get("value", "")) for h in message.get("payload", {}).get("headers", ())}
    name, addr = parseaddr(headers.get("from", ""))
    to = {a.lower() for _, a in getaddresses([headers.get("to", "")])}
    cc = {a.lower() for _, a in getaddresses([headers.get("cc", "")])}
    labels = set(message.get("labelIds", ()))
    sender = addr.lower()
    auto = headers.get("auto-submitted", "no").strip().lower() not in ("", "no")
    return MailItem(
        source="gmail", ref=str(message["id"]), thread=str(message.get("threadId", message["id"])),
        message_id=headers.get("message-id", ""), sender_name=name, sender_addr=sender,
        subject=headers.get("subject", ""), snippet=html.unescape(str(message.get("snippet", ""))),
        at=int(message.get("internalDate", 0)) / 1000,
        to_owner=not owner or owner in to, cc_owner=bool(owner) and owner in cc, from_owner=bool(owner) and sender == owner,
        list_id="list-id" in headers, list_unsubscribe="list-unsubscribe" in headers,
        bulk=headers.get("precedence", "").strip().lower() in ("bulk", "list", "junk") or auto,
        bulk_category=bool(labels & _BULK_CATEGORIES),
        github="x-github-reason" in headers or sender.endswith("@github.com"),
        link=f"https://mail.google.com/mail/#inbox/{message.get('threadId', message['id'])}")


def _bounded_union(old: list[str], new: list[str]) -> list[str]:
    seen: set[str] = set()
    merged = [i for i in (*old, *new) if not (i in seen or seen.add(i))]
    return merged[-MAX_PENDING:]
