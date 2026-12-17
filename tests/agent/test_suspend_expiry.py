"""Real expiry consumers must count suspend, without moving execution clocks (#126516)."""
import shlex
import sys
import time
from unittest.mock import patch

import pytest


# The clock that counts suspend on this host: CLOCK_BOOTTIME on Linux; on macOS
# CLOCK_MONOTONIC (Python's monotonic() there is mach_absolute_time, which stops).
_SUSPEND_CLOCK = time.CLOCK_MONOTONIC if sys.platform == "darwin" else getattr(time, "CLOCK_BOOTTIME", None)


def _advance_suspend(monkeypatch):
    # Advance ONLY the suspend-inclusive clock, as a real suspend does: a consumer
    # reading any other clock sees no time pass and keeps the stale value.
    clock = time.clock_gettime
    offset = [0.0]
    monkeypatch.setattr(time, "clock_gettime", lambda clock_id: clock(clock_id) + (
        offset[0] if clock_id == _SUSPEND_CLOCK else 0.0))
    return offset


@pytest.mark.platforms("linux", "macos")
def test_key_command_and_search_cache_expire_after_suspend(tmp_path, monkeypatch):
    from agent.command_token_source import CommandTokenSource
    from tools.web_result_cache import SearchMemo

    offset = _advance_suspend(monkeypatch)
    counter = tmp_path / "mints"
    script = tmp_path / "mint.py"
    script.write_text(
        "import json\nfrom pathlib import Path\n"
        f"p=Path({str(counter)!r})\n"
        "n=int(p.read_text())+1 if p.exists() else 1\np.write_text(str(n))\n"
        "print(json.dumps({'access_token':str(n), 'expires_in':3600}))\n",
        encoding="utf-8",
    )
    source = CommandTokenSource(f"{shlex.quote(sys.executable)} {shlex.quote(str(script))}")
    memo = SearchMemo()
    response = {"success": True, "data": {"web": []}}
    assert source() == source() == "1"
    memo.store("fixture", "query", 5, response)
    assert memo.lookup("fixture", "query", 5) == response
    offset[0] += 8 * 3600
    assert source() == "2"
    assert counter.read_text(encoding="utf-8-sig") == "2"
    assert memo.lookup("fixture", "query", 5) is None


@pytest.mark.platforms("linux", "macos")
def test_provider_reset_expires_after_suspend(monkeypatch):
    from agent.error_classifier import FailoverReason
    from tests.agent.test_provider_reset_cooldown import _agent_with_one_fallback, _fallback_client

    offset = _advance_suspend(monkeypatch)
    agent = _agent_with_one_fallback()
    try:
        with patch("agent.auxiliary_client.resolve_provider_client", return_value=(_fallback_client(), "gpt-5.5")):
            assert agent._try_activate_fallback(reason=FailoverReason.rate_limit,
                                              reset_at=time.time() + 3600)
        assert agent._restore_primary_runtime() is False
        offset[0] += 8 * 3600
        assert agent._restore_primary_runtime() is True
    finally:
        agent.close()


@pytest.mark.platforms("linux", "macos")
def test_suspend_during_acquisition_spends_the_token_lifetime(tmp_path, monkeypatch):
    """A token whose lifetime elapsed in a suspend mid-acquisition is refused, never cached."""
    import agent.command_token_source as cts

    offset = _advance_suspend(monkeypatch)
    real_mint = cts._mint
    suspend_once = [2 * 3600]

    def mint_across_suspend(*args):
        result = real_mint(*args)  # the real helper subprocess; the lid closes before it returns
        offset[0] += suspend_once.pop() if suspend_once else 0
        return result

    monkeypatch.setattr(cts, "_mint", mint_across_suspend)
    script = tmp_path / "mint.py"
    script.write_text("import json\nprint(json.dumps({'access_token':'t', 'expires_in':3600}))\n",
                      encoding="utf-8")
    source = cts.CommandTokenSource(f"{shlex.quote(sys.executable)} {shlex.quote(str(script))}")
    with pytest.raises(cts.CommandTokenError, match="expired while it was being minted"):
        source()
    assert source() == "t"  # nothing stale was cached; the next mint is honoured
