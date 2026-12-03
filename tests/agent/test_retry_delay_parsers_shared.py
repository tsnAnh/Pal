"""Invariants for the shared retry-delay parsers in ``agent/retry_utils.py``.

Cluster: every consumer of ``Retry-After`` / free-text reset grammars goes through one parser,
so an HTTP-date header or a "resets in 2 hours 5 minutes" body yields the same wait everywhere.
"""

from datetime import datetime, timedelta, timezone, UTC
from email.utils import format_datetime
from types import SimpleNamespace

import pytest

from agent.retry_utils import parse_retry_after_seconds, reset_delay_from_message


def _http_date(seconds_ahead: int) -> str:
    return format_datetime(datetime.now(UTC) + timedelta(seconds=seconds_ahead), usegmt=True)


class TestRetryAfterHeaderOneParser:
    def test_http_date_header_parsed_identically_at_formerly_divergent_sites(self):
        """The error-context extractor and nous_rate_guard used to float() the header and silently
        drop the RFC 7231 date form; both must now agree with the canonical."""
        from agent.agent_runtime_helpers import extract_api_error_context
        from agent.nous_rate_guard import _parse_reset_seconds
        import time

        header = _http_date(90)
        canonical = parse_retry_after_seconds(header)
        assert 85 <= canonical <= 90

        guard = _parse_reset_seconds({"Retry-After": header})
        assert guard is not None and abs(guard - canonical) < 2

        err = Exception("rate limited")
        err.response = SimpleNamespace(headers={"Retry-After": header})
        ctx = extract_api_error_context(err)
        assert 85 <= ctx["reset_at"] - time.time() <= 91

    def test_metrics_sender_clamps_on_top_of_the_shared_parser(self):
        from hermes_cli.observability.shared_metrics_sender import _retry_after_seconds

        assert _retry_after_seconds(_http_date(120), 7) in (119, 120)
        assert _retry_after_seconds("0", 7) == 1          # floor survives
        assert _retry_after_seconds("99999999", 7) == 86_400  # cap survives
        assert _retry_after_seconds("garbage", 7) == 7


class TestResetDelayOneTable:
    @pytest.mark.parametrize("message, seconds", [
        ("Weekly usage limit reached. Resets in 6hr 29min.", 6 * 3600 + 29 * 60),
        ("resets in 2 hours 5 minutes", 2 * 3600 + 5 * 60),
        ("Limit hit; resets in 45s", 45.0),
        ('"quotaResetDelay": "1500ms"', 1.5),
        ("please retry after 12 seconds", 12.0),
        # Both grammars in one body: the explicit retry-after wins (pool precedence), not the
        # multi-hour quota window.
        ("Rate limited. Retry after 30s; resets in 4hr", 30.0),
    ])
    def test_credential_pool_and_error_context_agree(self, message, seconds):
        """The pooled-credential cooldown and the UI's error context read the same table, so the
        long-form "hours/minutes" grammar (which the pool used to miss) resolves at both sites."""
        import time
        from agent.credential_pool import _normalize_error_context

        assert reset_delay_from_message(message) == pytest.approx(seconds)
        normalized = _normalize_error_context({"message": message})
        assert normalized["reset_at"] - time.time() == pytest.approx(seconds, abs=2)

    def test_no_grammar_means_no_reset(self):
        from agent.credential_pool import _normalize_error_context

        assert reset_delay_from_message("resets in the future, maybe") is None
        assert "reset_at" not in _normalize_error_context({"message": "resets in the future, maybe"})


class TestWallClockReset:
    """Claude plan limits say when they reopen as a wall-clock time in the account's zone."""

    NOW = datetime(2026, 12, 3, 10, 0, tzinfo=UTC)  # 17:00 in Asia/Ho_Chi_Minh
    ICT = "(Asia/Ho_Chi_Minh)"

    @pytest.mark.parametrize("message, seconds", [
        (f"You've hit your weekly limit · resets 6pm {ICT}", 3600),
        (f"You've hit your weekly limit · resets 6:30pm {ICT}", 5400),
        (f"You've hit your session limit · resets 6PM {ICT}", 3600),
        ("You've hit your session limit · resets 3pm (Asia/Ho_Chi_Minh)", 22 * 3600),
        (f"resets 4pm {ICT}", 23 * 3600),
        (f"resets 5pm {ICT}", 24 * 3600),
        (f"resets Dec 7, 6pm {ICT}", 4 * 86400 + 3600),
        (f"resets Dec 7 at 6pm {ICT}", 4 * 86400 + 3600),
        (f"resets December 7 at 6:30pm {ICT}", 4 * 86400 + 5400),
        (f"resets Jan 2, 6pm {ICT}", 30 * 86400 + 3600),
        ("resets 12am (UTC)", 14 * 3600),
        ("resets 12pm (UTC)", 2 * 3600),
        (f"retry after 30s; resets 6pm {ICT}", 30),
    ])
    def test_reads_the_next_such_time_in_the_named_zone(self, message, seconds):
        assert reset_delay_from_message(message, now=self.NOW) == pytest.approx(seconds)

    def test_a_day_with_a_clock_change_is_not_twenty_four_hours(self):
        before_spring_forward = datetime(2026, 3, 8, 2, 0, tzinfo=UTC)  # 21:00 EST on Mar 7
        assert reset_delay_from_message(
            "resets 9am (America/New_York)", now=before_spring_forward) == pytest.approx(11 * 3600)
        before_fall_back = datetime(2026, 11, 1, 4, 0, tzinfo=UTC)  # 00:00 EDT on Nov 1
        assert reset_delay_from_message(
            "resets 9am (America/New_York)", now=before_fall_back) == pytest.approx(10 * 3600)

    @pytest.mark.parametrize("message", [
        "resets 6pm",
        "resets 6pm (Mars/Olympus)",
        "resets 6pm (../../etc/passwd)",
        "resets 6pm ()",
        "resets 13pm (UTC)",
        "resets 0pm (UTC)",
        "resets 6:75pm (UTC)",
        "resets Feb 30, 6pm (UTC)",
        "resets Smarch 7, 6pm (UTC)",
        "resets Nov 29, 6pm (Asia/Ho_Chi_Minh)",
        "resets soon (UTC)",
    ])
    def test_unknown_zone_unparsable_time_or_a_reset_months_away_is_no_reset(self, message):
        assert reset_delay_from_message(message, now=self.NOW) is None

    def test_error_context_carries_the_instant_for_the_claude_subscription_shape(self, monkeypatch):
        import time
        from agent.agent_runtime_helpers import extract_api_error_context

        monkeypatch.setattr(time, "time", lambda: self.NOW.timestamp())
        error = RuntimeError(
            "Incomplete upstream response (first upstream attempt: status 429, capture incomplete, "
            "native retries denied: 0, upstream said: " + "x" * 480 + "): You've hit your weekly "
            f"limit · resets 6pm {self.ICT} (request_id=req_abc)")
        error.status_code = 429
        assert extract_api_error_context(error)["reset_at"] == pytest.approx(self.NOW.timestamp() + 3600)
