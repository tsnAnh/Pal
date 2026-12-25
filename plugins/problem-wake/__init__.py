"""Consume ``on_problem_report``: POST the report number to the ``problem-report`` webhook route."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import time
import urllib.request

from hermes_cli.config import cfg_get, get_env_value, load_config_readonly
from hermes_constants import get_hermes_home
from utils import read_json_or_empty

logger = logging.getLogger(__name__)

ROUTE = "problem-report"
TAKEN = frozenset({"accepted", "coalesced", "duplicate"})
TIMEOUT_SECONDS = 10


def _route_url(route: dict) -> str:
    extra = cfg_get(load_config_readonly(), "platforms", "webhook", "extra", default={})
    host = extra.get("host")
    host = "localhost" if not host or host in {"0.0.0.0", "::"} else host
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    profile = route.get("profile", "default")
    prefix = "" if profile == "default" else f"/p/{profile}"
    port = get_env_value("WEBHOOK_PORT") or extra.get("port", 8644)
    return f"http://{host}:{port}{prefix}/webhooks/{ROUTE}"


def _request(route: dict, report: int) -> urllib.request.Request:
    body = json.dumps({"report": report}).encode()
    secret = str(route["secret"])
    key = base64.b64decode(secret.removeprefix("whsec_")) if secret.startswith("whsec_") else secret.encode()
    # Stable per report: the listener drops a repeat, so a lost reply cannot wake the bot twice.
    delivery, sent_at = f"problem-report-{report}", str(int(time.time()))
    signature = hmac.new(key, f"{delivery}.{sent_at}.".encode() + body, hashlib.sha256).digest()
    return urllib.request.Request(_route_url(route), data=body, method="POST", headers={
        "Content-Type": "application/json", "webhook-id": delivery, "webhook-timestamp": sent_at,
        "webhook-signature": "v1," + base64.b64encode(signature).decode()})


def wake(report: int, **_) -> bool:
    route = read_json_or_empty(get_hermes_home() / "webhook_subscriptions.json").get(ROUTE)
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
