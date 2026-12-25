from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
import urllib.error
import urllib.request
from collections.abc import Callable

TAKEN = frozenset({"accepted", "coalesced", "duplicate"})
ATTEMPTS = 3
RETRY_SECONDS = 10
TIMEOUT_SECONDS = 20


def _request(url: str, secret: str, run: int, sent_at: int) -> urllib.request.Request:
    body = json.dumps({"run": run}).encode()
    key = base64.b64decode(secret.removeprefix("whsec_")) if secret.startswith("whsec_") else secret.encode()
    delivery = f"problem-release-{run}"
    signature = hmac.new(key, f"{delivery}.{sent_at}.".encode() + body, hashlib.sha256).digest()
    return urllib.request.Request(url, data=body, method="POST", headers={
        "Content-Type": "application/json", "webhook-id": delivery, "webhook-timestamp": str(sent_at),
        "webhook-signature": "v1," + base64.b64encode(signature).decode()})


def post(url: str, secret: str, run: int, *, sleep: Callable[[float], None] = time.sleep) -> bool:
    """Tell the bot's problem-release route that run *run* finished; the delivery id is the run, so a repeat is dropped."""
    for attempt in range(ATTEMPTS):
        try:
            with urllib.request.urlopen(_request(url, secret, run, int(time.time())), timeout=TIMEOUT_SECONDS) as reply:
                if json.loads(reply.read()).get("status") in TAKEN:
                    return True
        except (urllib.error.URLError, TimeoutError, ValueError):
            pass
        if attempt + 1 < ATTEMPTS:
            sleep(RETRY_SECONDS)
    return False
