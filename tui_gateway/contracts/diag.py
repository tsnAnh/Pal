from __future__ import annotations

from typing import Literal

from pydantic import Field

from gateway.problem_reports import (
    MAX_BLACK_BOX_BYTES,
    MAX_SCREENSHOT_BYTES,
    MAX_SENTENCE_CHARS,
    State,
)

from .base import Params, Result
from .registry import method

TracePattern = r"^[a-z0-9]{1,16}$"
FaultReason = Literal["forbidden", "owner_only", "invalid_params", "not_implemented", "not_found", "timeout",
                      "internal", "decode", "offline"]


class DiagRecentParams(Params):
    minutes: int = 10
    limit: int = 50
    method: str | None = Field(default=None, max_length=128)


class DiagFault(Result):
    ts: float
    trace: str
    method: str
    code: int | None = None
    reason: str
    device_kind: str
    device_name: str
    app_build: str
    gateway_version: str
    params_shape: str
    scope: str
    source: str


class DiagRecentResult(Result):
    faults: list[DiagFault]


class DiagReportParams(Params):
    trace: str = Field(pattern=TracePattern)
    source: Literal["transport", "decode"]
    reason: FaultReason
    method: str = Field(min_length=1, max_length=128)
    code: int | None = None


class DiagReportResult(Result):
    recorded: bool


ProblemPartPattern = r"^[A-Za-z0-9._:/-]{1,128}$"


class DiagProblemBlackBox(Params):
    version: Literal[1]
    body: str = Field(max_length=MAX_BLACK_BOX_BYTES)
    chat: str | None = None


class DiagProblemKey(Params):
    source: str = Field(pattern=ProblemPartPattern)
    method: str = Field(pattern=ProblemPartPattern)
    reason: str = Field(pattern=ProblemPartPattern)
    code: int | None = Field(default=None, ge=-(2**63), lt=2**63)


class DiagProblemSendParams(Params):
    key: str = Field(pattern=r"^[A-Za-z0-9-]{16,64}$")
    sentence: str = Field(default="", max_length=MAX_SENTENCE_CHARS)
    device: str = Field(max_length=128)
    app_version: str = Field(max_length=64)
    black_box: DiagProblemBlackBox
    include_chat: bool = False
    screenshot: str | None = Field(default=None, max_length=(MAX_SCREENSHOT_BYTES + 2) // 3 * 4)
    problem: DiagProblemKey | None = None


class DiagProblemSendResult(Result):
    report: int


class DiagProblemStatusParams(Params):
    report: int = Field(ge=1, lt=2**63)


class DiagProblemStatusResult(Result):
    report: int
    state: State
    joined: int
    workaround: str | None = None
    received_at: float


method("diag.recent", params=DiagRecentParams, result=DiagRecentResult,
       doc="Recent failed RPCs from the gateway's failure ledger, newest first: method, code, reason, device, app "
           "build, gateway version, trace and time. minutes is clamped to 1..10080 and limit to 1..200. Owner only.")
method("diag.report", params=DiagReportParams, result=DiagReportResult,
       doc="Record a failure the gateway could not see (transport: offline or timed out; decode: an unreadable "
           "response) under the app's trace id, with the calling device. method must be a registered method. "
           "Owner only.")
method("diag.problem.send", params=DiagProblemSendParams, result=DiagProblemSendResult,
       doc="Store a problem report privately and answer its number. The same key sends one report. black_box.chat "
           "is kept only with include_chat; secrets are masked; screenshot is base64 PNG or JPEG. Owner only.")
method("diag.problem.status", params=DiagProblemStatusParams, result=DiagProblemStatusResult,
       doc="Where a problem report stands: state, how many earlier reports of the same problem it joined, and an "
           "optional workaround. An unknown or expired number answers not_found. Owner only.")
