"""Host Claude sign-in (``methods_claude_login.py``).

Host-level by design: one Claude subscription serves every profile and bot, so there is no ``profile`` param.
No result carries the token, a prefix, a hash or a length.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from .base import Params, Result
from .registry import method


class ClaudeLoginStatus(Result):
    logged_in: bool
    plan: str
    source: Literal["token", "cli", "none"]
    cli_available: bool


class ClaudeLoginSetTokenParams(Params):
    token: str = Field(max_length=4096, repr=False)


method("claude_login.status", params=Params, result=ClaudeLoginStatus,
       doc="Whether the host's Claude Code is signed in to a Claude subscription, its plan name, whether the login "
           "is a pasted token or Claude Code's own, and whether Claude Code is installed. Never carries the token. "
           "4403 not an owner connection; 5103 could not be checked.")
method("claude_login.set_token", params=ClaudeLoginSetTokenParams, result=ClaudeLoginStatus,
       doc="Check a token made by `claude setup-token` against Claude Code and, only when it is accepted, keep it "
           "as the host's Claude login for every profile. The token travels only in this request and is never "
           "echoed or logged. 4101 not a valid token; 4102 Claude did not accept it; 4104 Claude Code is not "
           "installed; 4403 not an owner connection; 5103 could not be checked or saved, nothing changed.")
method("claude_login.clear", params=Params, result=ClaudeLoginStatus,
       doc="Remove the pasted Claude token from the host. 4403 not an owner connection; 5103 not removed.")
