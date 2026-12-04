from __future__ import annotations

import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from gateway.initiative.collectors._google import CALENDAR_SCOPES, GoogleApi, SessionFactory, authorized_session, token_grants
from gateway.initiative.collectors._support import (
    PASS_BUDGET_SECONDS, CollectorError, Deadline, cap_signals, remember, safe_text, signal_text)
from gateway.initiative.signals import Collected, Signal

_EVENTS = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
_FIELDS = ("items(id,status,summary,start,end,location,description,hangoutLink,conferenceData/entryPoints/uri,"
           "attachments/title,organizer(self,displayName,email),creator/self,attendees(self,responseStatus),"
           "transparency,recurringEventId,htmlLink,created)")
HORIZON = timedelta(days=7)
CONFLICT_HORIZON = timedelta(hours=48)
PREP_WINDOW = (45 * 60, 60 * 60)
MAX_EVENTS = 100
_KINDS = frozenset({"new", "moved", "cancelled", "removed", "overlap", "prep"})
MAX_OVERLAPS = 5
URGENT_WITHIN = 90 * 60
_URL = re.compile(r"(?i)https?://\S+")
_DOCUMENT = re.compile(
    r"(?i)docs\.google\.com|drive\.google\.com|notion\.(?:so|site)|figma\.com|dropbox\.com|\b(?:agenda|slides|deck|pre-?read|read before|prepare|bring)\b")


@dataclass(frozen=True, slots=True)
class Event:
    id: str
    title: str
    start_raw: str
    end_raw: str
    start: float
    end: float
    all_day: bool
    cancelled: bool
    mine: bool
    declined: bool
    needs_reply: bool
    busy: bool
    recurring: bool
    place: str
    has_link: bool
    documents: str
    organizer: str
    page: str | None
    created: float

    @property
    def timed(self) -> bool:
        return not self.all_day and not self.cancelled and not self.declined and self.busy and self.end > self.start


def parse_event(raw: Mapping[str, Any]) -> Event | None:
    start, end = raw.get("start") or {}, raw.get("end") or {}
    start_raw = str(start.get("dateTime") or start.get("date") or "")
    end_raw = str(end.get("dateTime") or end.get("date") or "")
    begin, finish = _epoch(start_raw), _epoch(end_raw)
    if not raw.get("id") or (begin is None and raw.get("status") != "cancelled"):
        return None
    me = next((a for a in raw.get("attendees") or () if a.get("self")), {})
    organizer = raw.get("organizer") or {}
    description = str(raw.get("description") or "")
    location = str(raw.get("location") or "")
    attachments = [str(a.get("title", "")) for a in raw.get("attachments") or ()]
    entry_points = (raw.get("conferenceData") or {}).get("entryPoints") or ()
    place = "" if _URL.search(location) else location
    return Event(
        id=str(raw["id"]), title=str(raw.get("summary") or "(no title)"), start_raw=start_raw, end_raw=end_raw,
        start=begin or 0.0, end=finish or begin or 0.0, all_day="date" in start and "dateTime" not in start,
        cancelled=raw.get("status") == "cancelled", mine=bool(organizer.get("self") or (raw.get("creator") or {}).get("self")),
        declined=me.get("responseStatus") == "declined", needs_reply=me.get("responseStatus") in ("needsAction", "tentative"),
        busy=raw.get("transparency") != "transparent", recurring=bool(raw.get("recurringEventId")), place=place,
        has_link=bool(raw.get("hangoutLink") or entry_points or _URL.search(f"{location} {description}")),
        documents=", ".join(attachments) or ("a document is named in the description" if _DOCUMENT.search(description) else ""),
        organizer=str(organizer.get("displayName") or organizer.get("email") or ""), page=raw.get("htmlLink"),
        created=_epoch(str(raw.get("created") or "")) or 0.0)


def _epoch(value: str) -> float | None:
    if not value:
        return None
    try:
        when = datetime.fromisoformat(value)
    except ValueError:
        return None
    return (when if when.tzinfo else when.replace(tzinfo=UTC)).timestamp()


def _stamp(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _when(raw: str) -> str:
    try:
        when = datetime.fromisoformat(raw)
    except ValueError:
        return raw
    return when.strftime("%a %d %b") if "T" not in raw else when.strftime("%a %d %b %H:%M %z")


def _minutes(seconds: float) -> int:
    return int(seconds // 60)


class CalendarCollector:
    name = "calendar"
    interval_seconds = 600

    def __init__(self, *, session_factory: SessionFactory = authorized_session, budget: float = PASS_BUDGET_SECONDS,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._sessions = session_factory
        self._budget = budget
        self._clock = clock

    def available(self, home: Path) -> bool:
        return token_grants(home, CALENDAR_SCOPES)

    def collect(self, home: Path, cursor: Mapping[str, object] | None, now: float) -> Collected:
        events = self._upcoming(self._api(home), now)
        known = {e.id: [e.start_raw, e.end_raw, e.title, e.start] for e in events if not e.cancelled}
        if cursor is None:
            return Collected((), {"at": now, "events": known, "emitted": []})
        emitted = [str(k) for k in cursor.get("emitted", ())]  # type: ignore[union-attr]
        found = [s for s in (*self._changes(events, cursor, now), *self._conflicts(events, now), *self._prep(events, now))
                 if s.key not in emitted]
        signals = cap_signals(found, lambda more: Signal(
            key=f"calendar:more:{found[0].key}", source="calendar", story="calendar:more",
            text=f"and {more} more calendar changes", at=now, trusted=True))
        return Collected(signals, {"at": now, "events": known, "emitted": remember(emitted, (s.key for s in signals))})

    def still_true(self, home: Path, signal: Signal) -> bool:
        parts = signal.key.split(":")
        if len(parts) < 4 or parts[0] != "calendar":
            return True
        kind, ids = parts[1], parts[2:-1]
        if kind not in _KINDS:
            return True
        epoch = float(parts[-1]) if re.fullmatch(r"\d+(?:\.\d+)?", parts[-1]) else None
        try:
            api = self._api(home)
            found = [self._event(api, event_id) for event_id in ids]
        except CollectorError:
            return True
        if kind == "overlap":
            return all(e is not None and e.timed for e in found) and found[0].start < found[1].end and found[1].start < found[0].end  # type: ignore[union-attr]
        [event] = found
        if kind in ("cancelled", "removed"):
            return event is None or event.cancelled
        return event is not None and not event.cancelled and (epoch is None or int(event.start) == int(epoch))

    def _api(self, home: Path) -> GoogleApi:
        return GoogleApi(home, Deadline(self._budget, self._clock), self._sessions)

    @staticmethod
    def _event(api: GoogleApi, event_id: str) -> Event | None:
        raw = api.get(f"{_EVENTS}/{event_id}", {}, missing=None)
        return None if raw is None else parse_event(raw)

    @staticmethod
    def _upcoming(api: GoogleApi, now: float) -> list[Event]:
        page = api.get(_EVENTS, {
            "timeMin": _stamp(now), "timeMax": _stamp(now + HORIZON.total_seconds()), "singleEvents": "true",
            "orderBy": "startTime", "showDeleted": "true", "maxResults": MAX_EVENTS, "fields": _FIELDS})
        return [e for e in (parse_event(r) for r in page.get("items", ())) if e is not None]

    @staticmethod
    def _changes(events: list[Event], cursor: Mapping[str, object], now: float) -> list[Signal]:
        known: Mapping[str, list[Any]] = cursor.get("events", {})  # type: ignore[assignment]
        last = float(cursor.get("at", now))  # type: ignore[arg-type]
        out: list[Signal] = []
        seen: set[str] = set()
        for event in events:
            before = known.get(event.id)
            seen.add(event.id)
            if event.cancelled and before:
                out.append(_cancelled(event.id, before, now))
            elif event.cancelled or event.declined:
                continue
            # an event that only slid into the seven-day window is not new
            elif before is None and event.created > last and not event.mine:
                out.append(_new(event, now))
            elif before is not None and before[:2] != [event.start_raw, event.end_raw]:
                out.append(_moved(event, before, now))
        if len(events) < MAX_EVENTS:
            out += [_removed(i, v, now) for i, v in known.items() if i not in seen and v[3] > now]
        return out

    @staticmethod
    def _conflicts(events: list[Event], now: float) -> list[Signal]:
        near = sorted((e for e in events if e.timed and e.start < now + CONFLICT_HORIZON.total_seconds()), key=lambda e: e.start)
        pairs = [(a, b) for i, a in enumerate(near) for b in near[i + 1:] if b.start < a.end]
        return [_overlap(a, b, now) for a, b in pairs[:MAX_OVERLAPS]]

    @staticmethod
    def _prep(events: list[Event], now: float) -> list[Signal]:
        low, high = PREP_WINDOW
        return [_prep(e, now) for e in events if e.timed and low <= e.start - now <= high and _needs_prep(e)]


def _needs_prep(event: Event) -> bool:
    return bool(event.documents) or (not event.recurring and (event.has_link or bool(event.place)))


def _cancelled(event_id: str, before: list[Any], now: float) -> Signal:
    return Signal(
        key=f"calendar:cancelled:{event_id}:{int(before[3])}", source="calendar", story=f"calendar:{event_id}",
        text=signal_text((f"Cancelled: {safe_text(before[2], 80)}", f"Was: {_when(before[0])}")),
        at=now, urgent=0 <= before[3] - now <= URGENT_WITHIN)


def _removed(event_id: str, before: list[Any], now: float) -> Signal:
    return Signal(
        key=f"calendar:removed:{event_id}:{int(before[3])}", source="calendar", story=f"calendar:{event_id}",
        text=signal_text((f"No longer on the calendar for the next week: {safe_text(before[2], 80)}", f"Was: {_when(before[0])}")),
        at=now, urgent=0 <= before[3] - now <= URGENT_WITHIN)


def _new(event: Event, now: float) -> Signal:
    return Signal(
        key=f"calendar:new:{event.id}:{int(event.start)}", source="calendar", story=f"calendar:{event.id}",
        text=signal_text((
            f"New {'invitation' if event.needs_reply else 'event'}: {safe_text(event.title, 80)}",
            f"When: {_when(event.start_raw)}",
            f"Organizer: {safe_text(event.organizer, 60)}" if event.organizer else "",
            "It waits for your answer." if event.needs_reply else "")),
        at=now, link=event.page)


def _moved(event: Event, before: list[Any], now: float) -> Signal:
    return Signal(
        key=f"calendar:moved:{event.id}:{int(event.start)}", source="calendar", story=f"calendar:{event.id}",
        text=signal_text((f"Moved: {safe_text(event.title, 80)}", f"Was: {_when(before[0])}", f"Now: {_when(event.start_raw)}")),
        at=now, urgent=0 <= event.start - now <= URGENT_WITHIN or 0 <= before[3] - now <= URGENT_WITHIN, link=event.page)


def _overlap(first: Event, second: Event, now: float) -> Signal:
    return Signal(
        key=f"calendar:overlap:{first.id}:{second.id}:{int(first.start)}", source="calendar", story=f"calendar:{first.id}",
        text=signal_text((
            "Two events overlap:", f"{safe_text(first.title, 70)}, {_when(first.start_raw)}",
            f"{safe_text(second.title, 70)}, {_when(second.start_raw)}")),
        at=now, urgent=first.start - now <= URGENT_WITHIN, link=first.page)


def _prep(event: Event, now: float) -> Signal:
    return Signal(
        key=f"calendar:prep:{event.id}:{int(event.start)}", source="calendar", story=f"calendar:{event.id}",
        text=signal_text((
            f"Starts in {_minutes(event.start - now)} minutes: {safe_text(event.title, 80)}",
            f"When: {_when(event.start_raw)}",
            f"Where: {safe_text(event.place, 80)}" if event.place else "",
            "It has a video link." if event.has_link else "",
            f"Reading: {safe_text(event.documents, 100)}" if event.documents else "")),
        at=now, link=event.page)


COLLECTOR = CalendarCollector()
