"""Consume ``on_problem_report``: POST the report number to the ``problem-report`` webhook route."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import time
import urllib.request

logger = logging.getLogger(__name__)

ROUTE = "problem-report"
TAKEN = frozenset({"accepted", "coalesced", "duplicate"})
TIMEOUT_SECONDS = 10


def _request(route: dict, report: int) -> urllib.request.Request:
    from hermes_cli.webhook import _route_url

    body = json.dumps({"report": report}).encode()
    secret = str(route["secret"])
    key = base64.b64decode(secret.removeprefix("whsec_")) if secret.startswith("whsec_") else secret.encode()
    # Stable per report: the listener drops a repeat, so a lost reply cannot wake the bot twice.
    delivery, sent_at = f"problem-report-{report}", str(int(time.time()))
    signature = hmac.new(key, f"{delivery}.{sent_at}.".encode() + body, hashlib.sha256).digest()
    return urllib.request.Request(_route_url(ROUTE, route), data=body, method="POST", headers={
        "Content-Type": "application/json", "webhook-id": delivery, "webhook-timestamp": sent_at,
        "webhook-signature": "v1," + base64.b64encode(signature).decode()})


def wake(report: int, **_) -> bool:
    from hermes_cli.webhook import _load_subscriptions

    route = _load_subscriptions().get(ROUTE)
    if not route or not route.get("secret"):
        logger.warning("problem report %d not delivered: no webhook route named %s", report, ROUTE)
        return False
    try:
        local = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with local.open(_request(route, report), timeout=TIMEOUT_SECONDS) as response:
            taken = json.loads(response.read()).get("status") in TAKEN
    except (OSError, ValueError) as exc:
        logger.warning("problem report %d not delivered (%s)", report, type(exc).__name__)
        return False
    if not taken:
        logger.warning("problem report %d not delivered: the route did not accept it", report)
    return taken


def register(ctx) -> None:
    ctx.register_hook("on_problem_report", wake)
