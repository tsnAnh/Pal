from __future__ import annotations

import re
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

from gateway import reach, reach_log
from gateway.initiative import chat
from gateway.initiative.notice import Reaction
from gateway.initiative.settings import Settings
from gateway.initiative.store import Round
from gateway.reach_policy import INITIATIVE_DOMAIN, Verdict, judge, load_policy

TITLE_CHARS = 90
REACTION_ROUNDS = 3
REACTION_MIN_AGE_SECONDS = 30 * 60
ANSWER_WINDOW_SECONDS = 6 * 60 * 60
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def _probe() -> reach.Offer:
    return reach.Offer(producer_key="initiative:probe", domain=INITIATIVE_DOMAIN, kind=reach.OfferKind.NOTIFY,
                       consent=reach.Consent.INITIATED, title="", body="")


def _local_time(now: float) -> datetime:
    from hermes_time import get_timezone
    return datetime.fromtimestamp(now, tz=get_timezone())


def verdicts(home: Path, settings: Settings, now: float) -> tuple[Verdict, Verdict]:
    from hermes_cli.config_effective import load_user_config_effective
    policy = load_policy(load_user_config_effective(Path(home) / "config.yaml", want_deepcopy=False))
    view, local = reach_log.current_view(home, now), _local_time(now)
    urgent = replace(policy, min_gap=timedelta(0), quiet=None if settings.urgent_in_quiet_hours else policy.quiet)
    return judge(_probe(), policy, view, local), judge(_probe(), urgent, view, local)


def autonomy_line(home: Path) -> str:
    from gateway.autonomy import load_autonomy, prompt_line
    from hermes_cli.config_effective import load_user_config_effective
    return prompt_line(load_autonomy(load_user_config_effective(Path(home) / "config.yaml", want_deepcopy=False)))


def push(home: Path, round_id: str, text: str) -> str | None:
    clean = " ".join(text.split())
    head, tail = (_SENTENCE_END.split(clean, maxsplit=1) + [""])[:2]
    title, body = (head, tail) if len(head) <= TITLE_CHARS else (head[:TITLE_CHARS - 1] + "…", clean)
    item = reach.Offer(producer_key=f"initiative:{round_id}", domain=INITIATIVE_DOMAIN, kind=reach.OfferKind.NOTIFY,
                       consent=reach.Consent.INITIATED, title=title, body=body)
    delivery = reach.offer_threadsafe(home, item, wait=True)
    return delivery.offer_id if delivery is not None and delivery.offer_id else None


def _reaction(home: Path, told: Round, chat_id: str, now: float) -> str:
    finished = told.finished_at or told.created_at
    if now - finished < REACTION_MIN_AGE_SECONDS:
        return "too new to tell"
    if chat.owner_replied_between(home, chat_id, finished, finished + ANSWER_WINDOW_SECONDS):
        return "answered"
    row = reach_log.get(home, told.offer_id) if told.offer_id else None
    return {"acted": "opened", "dismissed": "dismissed"}.get((row or {}).get("outcome") or "", "ignored")


def reactions(home: Path, rounds: list[Round], chat_id: str, now: float) -> list[Reaction]:
    return [Reaction(r.finished_at or r.created_at, _reaction(home, r, chat_id, now)) for r in rounds[:REACTION_ROUNDS]]
