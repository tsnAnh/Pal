from __future__ import annotations

from .base import Payload, Result, WireEnum
from .common import ProfileParams
from .registry import event, method


class CronOfferStatus(WireEnum):
    pending = "pending"
    accepted = "accepted"
    dismissed = "dismissed"
    expired = "expired"


class CronOffer(Result):
    """A routine proposed to the owner. Nothing runs until they accept it."""

    id: str
    title: str
    when: str | None = None
    task: str | None = None
    sends_to: str | None = None
    created_at: str | None = None
    status: CronOfferStatus
    session_id: str | None = None
    source: str | None = None
    job_id: str | None = None
    tool_call_id: str | None = None
    first_run_at: str | None = None


class CronOffersListParams(ProfileParams):
    session_id: str | None = None
    include_settled: bool = False


class CronOffersListResult(Result):
    offers: list[CronOffer]
    enabled: bool | None = None


class CronOffersEnabledParams(ProfileParams):
    enabled: bool


class CronOffersEnabledResult(Result):
    enabled: bool


class CronOfferParams(ProfileParams):
    id: str


class CronOfferRefusal(WireEnum):
    not_found = "not_found"
    already_accepted = "already_accepted"
    already_dismissed = "already_dismissed"
    expired = "expired"
    invalid_job = "invalid_job"
    not_scheduled = "not_scheduled"
    busy = "busy"
    unavailable = "unavailable"


class CronOfferAnswerResult(Result):
    """``ok`` is this call's own effect. A repeated answer changes nothing and names the one that stands in
    ``reason``; ``job_id`` is the routine an accept created, on a repeated accept too."""

    ok: bool
    status: CronOfferStatus | None = None
    job_id: str | None = None
    reason: CronOfferRefusal | None = None
    first_run_at: str | None = None


class CronOfferChange(Payload):
    id: str
    status: CronOfferStatus
    session_id: str | None = None


class CronOffersChangedPayload(Payload):
    profile: str
    offers: list[CronOfferChange]


method("cron.offers.list", params=CronOffersListParams, result=CronOffersListResult,
       doc="Routines waiting for the owner's answer in this profile, oldest first; session_id keeps one chat's. "
           "include_settled adds the newest offers a bot made that were answered or ran out.")
method("cron.offers.accept", params=CronOfferParams, result=CronOfferAnswerResult,
       doc="Accept one offered routine: its job is created once and job_id names it. not_scheduled means the job is "
           "saved but its first run could not be registered. Owner connections only.")
method("cron.offers.dismiss", params=CronOfferParams, result=CronOfferAnswerResult,
       doc="Turn one offered routine down; the same routine is not offered again. Owner connections only.")
method("cron.offers.set_enabled", params=CronOffersEnabledParams, result=CronOffersEnabledResult,
       doc="Let this bot offer routines, or stop it; offers already waiting stay. Owner connections only.")
event("cron.offers.changed", CronOffersChangedPayload,
      doc="Offered routines were made, accepted, dismissed or expired, sent for the bot's profile. A burst between two "
          "checks arrives as the latest status.")
