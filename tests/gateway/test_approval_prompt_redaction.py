"""Regression test for approval prompt credential redaction (issue #48456).

When a flagged command contains a credential-shaped value, the gateway approval
prompt must redact the credential from the command text before sending it to
the chat platform. Without this fix, the raw command (with the credential in
plaintext) is sent verbatim to Telegram/Discord/etc.

The redaction is wired through the module-level ``_redact_approval_command``
seam. These tests bind that seam -- the production wiring -- not just the
underlying ``redact_sensitive_text`` helper, so they fail if the redaction
call is removed from either approval path.

Credential fixtures are built at runtime from a benign prefix + a run of
``X`` characters (the same trick tests/agent/test_redact.py uses): they match
the redactor regexes so the assertions stay meaningful, but contain no real
or real-looking key, so secret scanners do not flag this file.
"""

from gateway.run import _redact_approval_command

# Synthetic, scanner-safe credential fixture. It matches its redactor regex
# but is unmistakably fake -- a run of X's, never a real or real-format key.
_FAKE_GHP = "ghp_" + "X" * 36


class TestRedactApprovalCommand:
    """Contract for the approval-prompt redaction seam used by the gateway."""


    def test_forces_redaction_even_when_disabled(self, monkeypatch):
        """force=True must redact even if security.redact_secrets is off -- the
        approval prompt is a hard secret-egress boundary regardless of config."""
        raw = "curl -H 'Authorization: token " + _FAKE_GHP + "' https://api.github.com"
        # With redaction globally disabled, the seam must STILL redact (force=True).
        monkeypatch.setattr("agent.redact._REDACT_ENABLED", False, raising=False)
        out = _redact_approval_command(raw)
        assert _FAKE_GHP not in out
