"""Collectors, by name. Each watches one source and speaks the ``Signal`` contract; none calls a model.

- ``mail``: new inbox mail that passes the noise filter, from a connected Google account or a himalaya mailbox.
- ``calendar``: new, moved and cancelled events, double bookings, and prep for what starts within the hour.
- ``github``: review requests, mentions, assignments, and the review, check and merge state of the owner's pull requests.
"""

from __future__ import annotations

from gateway.initiative.collectors.calendar import CalendarCollector
from gateway.initiative.collectors.github import GithubCollector
from gateway.initiative.collectors.mail import MailCollector
from gateway.initiative.signals import Collector

COLLECTORS: dict[str, Collector] = {c.name: c for c in (MailCollector(), CalendarCollector(), GithubCollector())}

__all__ = ["COLLECTORS"]
