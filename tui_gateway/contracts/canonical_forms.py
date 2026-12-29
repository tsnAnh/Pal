"""Secure ask-forms (``gateway/session_secure_form.py``): the bot's ``secure_form`` tool shows the owner a
private form in the app; the submitted values go into the Hermes Vault and nowhere else.

``form.request`` / ``form.settled`` events carry labels and field names only. ``form.submit`` carries the
owner's values: they are never echoed in a result, an event, a log line or a validation error.
"""

from __future__ import annotations

from typing import Literal

from pydantic import ConfigDict, Field

from .base import Params, Result
from .registry import canonical_method

FormKind = Literal["secret", "credential", "takeover", "connector", "permission"]


class FormFieldCard(Result):
    id: str
    label: str
    secret: bool
    optional: bool
    help: str | None = None
    placeholder: str | None = None


class FormWaitingWork(Result):
    origin: Literal["chat", "cron", "bot", "messaging"]
    name: str | None = None
    since: float


class CanonicalPendingForm(Result):
    """One open form as ``form.request`` publishes it and ``session.resume`` replays it."""

    kind: Literal["form"]
    prompt_id: str
    execution_generation: int
    form_kind: FormKind
    title: str
    purpose: str | None = None
    site: str | None = None
    steps: list[str] | None = None
    service: str | None = None
    service_name: str | None = None
    fields: list[FormFieldCard]
    expires_at: float | None = None
    timeout_s: int | None = None
    capabilities: list[str] | None = None
    connected: bool | None = None
    created_at: float | None = None
    waiting: list[FormWaitingWork] | None = None


class FormSubmitParams(Params):
    model_config = ConfigDict(extra="forbid", populate_by_name=True, defer_build=True, hide_input_in_errors=True)

    session_id: str
    execution_generation: int
    prompt_id: str
    values: dict[str, str] = Field(repr=False)


class FormCancelParams(Params):
    session_id: str
    execution_generation: int
    prompt_id: str


class FormSubmitResult(Result):
    status: Literal["submitted", "expired", "already_resolved", "failed"]
    handles: dict[str, str] | None = None
    message: str | None = None


class FormCancelResult(Result):
    status: Literal["cancelled", "expired", "already_resolved"]


canonical_method("form.submit", params=FormSubmitParams, result=FormSubmitResult,
                 doc="Generation-fenced submit of a pending secure form (capability secure-form-v1). The values go "
                     "straight into the Hermes Vault, a login into the owner's password manager when it takes new logins; "
                     "the result carries a status and handles, never a value, and in message what the owner should "
                     "know, such as a login kept in the Pal vault because 1Password is read-only. "
                     "failed = nothing stored, the form stays pending. A takeover hand-back is values {}.")
canonical_method("form.cancel", params=FormCancelParams, result=FormCancelResult,
                 doc="Generation-fenced close of a pending secure form: the bot is told it was cancelled, nothing is stored.")
