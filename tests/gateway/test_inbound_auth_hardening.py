"""Inbound webhook/callback auth: every remote-supplied secret or signature goes through a
timing-safe compare that fails closed on hostile input. (The signed-timestamp replay-window cases left
core with the Feishu and WeCom adapters; their plugins test them.)"""

import hmac

import pytest


SECRET = "s3cret"
# A byte that is not UTF-8 reaches handlers as a lone surrogate (aiohttp surrogate-escapes header
# bytes; JSON decodes "\udcff" escapes to the same), so it is the hostile input that matters.
_HOSTILE = "tök\udcff"


def _a2a(presented: str) -> bool:
    from plugins.platforms.a2a.security import A2ASecurityContext
    ctx = A2ASecurityContext(bearer_token=SECRET, peer_tokens=(), trusted_peers=frozenset(),
                             allow_all_users=False, requested_host="0.0.0.0", push_secret=SECRET)
    return ctx.authenticate(f"Bearer {presented}", "10.0.0.1") is not None


@pytest.mark.parametrize("accepts", [_a2a], ids=["a2a"])
def test_presented_secret_is_compared_timing_safe_and_fails_closed(accepts, monkeypatch):
    calls = []
    real = hmac.compare_digest
    monkeypatch.setattr(hmac, "compare_digest", lambda a, b: calls.append(1) or real(a, b))

    assert accepts(SECRET)
    assert calls, "the secret was not compared with hmac.compare_digest"
    assert not accepts(SECRET + "x")
    assert not accepts(_HOSTILE)


