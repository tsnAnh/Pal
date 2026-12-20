from __future__ import annotations

import base64
import json
import time
from typing import Any

NOUS_INVOKE_SCOPE = "inference:invoke"


def b64url(obj: dict[str, Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(obj).encode()).rstrip(b"=").decode()


def make_jwt(tag: str, *, ttl_s: int = 3600, scope: str = NOUS_INVOKE_SCOPE) -> str:
    claims = {"sub": "oauth-e2e-user", "scope": scope, "exp": int(time.time()) + ttl_s, "tag": tag}
    return ".".join([b64url({"alg": "none", "typ": "JWT"}), b64url(claims), "sig"])
