"""Server→client requests: the backend asks the renderer a question (``server_requests.send``).

Every entry is one request method: the ``params`` the frame carries (``session_id`` is added by
the transport and declared on the shared base) and the ``result`` the client answers with. The
``request.cancel`` event that withdraws an open request lives here too.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, model_validator

from .base import JsonValue, Params, Payload, Result, WireEnum
from .common import ApprovalDraft
from .registry import event, server_request


class ServerRequestParams(Params):
    """Every request frame's params start with the session the question belongs to."""

    session_id: str


class ValueResult(Result):
    """The answer to any one-string prompt (sudo, secret, vault prompts, desktop bridges):
    ``''`` means skipped / declined."""

    value: str


# ── clarify ───────────────────────────────────────────────────────────────────────────────────


class ClarifyQuestion(Params):
    qid: str
    question: str
    choices: list[str] | None = None
    multi_select: bool = False


class ClarifyRequestParams(ServerRequestParams):
    """``answers`` rides only on a reconnect replay (locks the server already accepted; null = skipped)."""

    questions: list[ClarifyQuestion]
    answers: dict[str, str | None] | None = None
    # A plugin command's ``ctx.ask_choice``: the ``ask_owner`` its ``slash.exec`` carried, so the viewer
    # that ran it answers it on the command's waiter, not in the turn's clarify (absent: the turn's own).
    owner: str | None = None


class ClarifyResult(Result):
    """``{answers}`` for the whole set (early locks go through the ``clarify.lock`` RPC); a response
    without ``answers`` is cancel-all. ``outcome`` (optional): how the viewer's own panel ended, as
    main's classic CLI reports it (``timed_out`` keeps the answers locked before its deadline)."""

    answers: dict[str, str | None] | None = None
    outcome: Literal["submitted", "timed_out", "cancelled"] | None = None


server_request("clarify", params=ClarifyRequestParams, result=ClarifyResult,
               doc="The clarify tool: ask the user 1-5 questions.")



# ── approval ──────────────────────────────────────────────────────────────────────────────────


class ApprovalChoice(WireEnum):
    once = "once"
    always = "always"
    deny = "deny"


class ApprovalKind(WireEnum):
    command = "command"
    access = "access"
    network = "network"


class ApprovalAccessLevel(WireEnum):
    read = "read"
    read_write = "read_write"


class ApprovalEffectAction(WireEnum):
    send = "send"
    draft = "draft"
    delete = "delete"


class ApprovalEffect(Params):
    """What a connector call will do, read from its own arguments (``tools/connectors/effects.py``):
    who receives it, the signed-in account that acts (null until a call on that connector has
    reported one), whether it can be undone (null when unknown), and what the card did not read."""

    action: ApprovalEffectAction
    recipients: list[str] = Field(default_factory=list)
    account: str | None = None
    reversible: bool | None = None
    unreadable: list[str] = Field(default_factory=list)


class ApprovalRequestParams(ServerRequestParams):
    """``tui_gateway/server.py::_approval_request_payload`` — the command is redacted server-side.

    ``kind`` selects the card; absent means ``command``. A sandbox asks for a folder with
    ``access`` (``path``, and ``access`` read or read_write) and for a site with ``network``
    (``host``, and an optional display ``label``). ``risk`` is one short line shown under the
    folder or site. On those two kinds ``once`` allows until the sandbox is switched off and
    ``always`` saves the rule; a ``deny`` answer may carry the user's ``reason``.

    An ``access`` request without a ``path`` and a ``network`` request without a ``host`` are
    refused: the desktop answers with an error and shows no card. A card that outlives its turn
    stays on screen only while its sender lists it in ``approval.pending``: the desktop removes
    a card that list does not name."""

    request_id: str
    command: str = ""
    description: str = ""
    choices: list[ApprovalChoice] = Field(default_factory=list)
    draft: ApprovalDraft | None = None
    tool_name: str | None = None
    session_id_hint: str | None = Field(default=None, alias="gateway_session_id")
    kind: ApprovalKind | None = None
    path: str | None = None
    access: ApprovalAccessLevel | None = None
    host: str | None = None
    label: str | None = None
    risk: str | None = None
    effect: ApprovalEffect | None = None
    # The approval queue entry carries tool-specific context the card may render; the closed set
    # of keys is owned by approval/gate.py, so it stays open here.
    model_config = Params.model_config | {"extra": "allow"}

    @model_validator(mode="after")
    def _names_its_folder_or_site(self) -> ApprovalRequestParams:
        if self.kind == ApprovalKind.access and not (self.path or "").strip():
            raise ValueError("an access request needs a path")
        if self.kind == ApprovalKind.network and not (self.host or "").strip():
            raise ValueError("a network request needs a host")
        return self


class ApprovalResult(Result):
    """``reason``: why the user denied an ``access`` or ``network`` card; command approvals ignore it."""

    choice: ApprovalChoice
    all: bool | None = None
    edited_text: str | None = None
    reason: str | None = None


server_request("approval", params=ApprovalRequestParams, result=ApprovalResult,
               doc="An outbound send or a spend or payment consent awaits the user's decision.")


# ── one-string prompts ────────────────────────────────────────────────────────────────────────


class SudoRequestParams(ServerRequestParams):
    """Original command, redacted server-side before any password-injection rewrite."""

    command: str = ""


server_request("sudo", params=SudoRequestParams, result=ValueResult,
               doc="Masked sudo password for the terminal tool.")


class SecretRequestParams(ServerRequestParams):
    env_var: str
    prompt: str
    metadata: dict[str, JsonValue] | None = None


server_request("secret", params=SecretRequestParams, result=ValueResult,
               doc="Masked value for a named env var (skills / setup flows).")


class VaultUnlockRequestParams(ServerRequestParams):
    backend: str
    display_name: str


server_request("vault.unlock_prompt", params=VaultUnlockRequestParams, result=ValueResult,
               doc="Master password to unlock an external password manager for this session.")


class VaultSaveLoginRequestParams(ServerRequestParams):
    origin: str
    site: str


server_request("vault.save_login", params=VaultSaveLoginRequestParams, result=ValueResult,
               doc="Save a login for a site the agent is about to fill; the answer is JSON {identifier, password}.")


class VaultCodeRequestParams(ServerRequestParams):
    site: str | None = None
    hint: str | None = None


server_request("vault.code", params=VaultCodeRequestParams, result=ValueResult,
               doc="A one-time / 2FA code the user reads from their device.")


# ── desktop GUI bridges ───────────────────────────────────────────────────────────────────────


class PreviewVaultOperation(Params):
    """Internal vault transport, never arguments exposed to the model."""

    operation: Literal["open", "evaluate", "close"]
    target: str | None = None
    expression: str | None = None


class PreviewActRequestParams(ServerRequestParams):
    """The in-app browser preview's action fields; ``vault`` is ``browser_vault``'s preview transport."""

    action: str
    ref: str | None = None
    selector: str | None = None
    text: str | None = None
    key: str | None = None
    submit: bool | None = None
    full: bool | None = None
    to: str | None = None
    amount: int | None = None
    max: int | None = None
    allow_shortcut: bool | None = None
    vault: PreviewVaultOperation | None = None


server_request("preview.act", params=PreviewActRequestParams, result=ValueResult,
               doc="Click / type / scroll / annotate inside the in-app browser preview.")


class PluginRequestParams(ServerRequestParams):
    """``ctx.request_client`` (``hermes_cli/plugin_rpc.py``): a plugin's Python half asking its own
    desktop half. ``plugin`` is the sender's plugin id (the host routes on it, a plugin can only ask
    its own half); ``payload`` is the plugin's own JSON."""

    plugin: str
    name: str
    payload: JsonValue = None


class PluginRequestResult(Result):
    """``ok`` with the handler's ``value``, or ``ok: false`` with ``error`` (no handler registered,
    or the handler threw)."""

    ok: bool
    value: JsonValue = None
    error: str | None = None


server_request("plugin.request", params=PluginRequestParams, result=PluginRequestResult,
               doc="A plugin's Python half asks the desktop half of the same plugin (ctx.onRequest).")


# ── the user's computer (device bridge) ───────────────────────────────────────────────────────
# Sent ONLY to the connection that declared ``client.capabilities {device}``. Electron's main process
# is the authority: it checks the setting and the grant on every exec. Errors: 4403 refused (setting
# Off, missing/expired grant), 4404 another device (this window declines), 4500 could not run.


class DeviceRequestParams(ServerRequestParams):
    #: The ``UserDeviceDescriptor.device_id`` the backend means; any other install declines (4404).
    device_id: str
    #: The profile whose session this is (the agent the app judges the setting for). Absent from a
    #: backend that cannot attribute it: the app then applies that machine's strictest setting.
    profile: Annotated[str, Field(min_length=1, max_length=200)] | None = None


class DeviceAuthorizeRequestParams(DeviceRequestParams):
    """Ask before one tool call acts on the user's computer. ``mode: always`` answers at once with a
    ``session`` grant; ``mode: ask`` shows a consent card (Allow once / Allow for this chat / Deny)."""

    #: The model tool ("terminal", "write_file", "computer_use").
    tool: Annotated[str, Field(max_length=64)]
    #: One line naming the action ("Run a command", "Edit C:\\Users\\tek\\notes.txt").
    summary: Annotated[str, Field(max_length=500)]
    #: The full command / path / input the card shows in a scroll box, never truncated.
    detail: Annotated[str, Field(max_length=1_000_000)] | None = None
    tool_call_id: Annotated[str, Field(max_length=200)] | None = None


class DeviceAuthorizeResult(Result):
    """``grant`` to carry on each ``device.exec`` of this tool call, or ``denied``. A ``session`` grant
    covers later calls in the same chat until it expires, the app restarts or the setting changes."""

    grant: Annotated[str, Field(max_length=200)] | None = None
    scope: Literal["once", "session"] | None = None
    expires_in_s: int | None = None
    denied: bool | None = None
    reason: Annotated[str, Field(max_length=500)] | None = None


class DeviceExecRequestParams(DeviceRequestParams):
    """Run one shell script on the user's computer with the device's POSIX shell (``bash -c``; ``-l``
    when ``login``), stdin from ``stdin``, combined stdout+stderr captured."""

    exec_id: Annotated[str, Field(min_length=1, max_length=64)]
    grant: Annotated[str, Field(max_length=200)]
    command: str
    login: bool = False
    timeout_s: Annotated[int, Field(ge=1, le=86_400)] = 180
    stdin: str | None = None
    cwd: Annotated[str, Field(max_length=4096)] | None = None


class DeviceExecResult(Result):
    #: Combined stdout+stderr (UTF-8, lossy); the TAIL is kept past the app's cap and ``truncated`` set.
    output: str
    exit_code: int
    truncated: bool = False


class DeviceCancelRequestParams(DeviceRequestParams):
    exec_id: Annotated[str, Field(min_length=1, max_length=64)]


class DeviceCancelResult(Result):
    cancelled: bool


class DeviceReleaseRequestParams(DeviceRequestParams):
    grant: Annotated[str, Field(max_length=200)]


class DeviceReleaseResult(Result):
    released: bool = True


server_request("device.authorize", params=DeviceAuthorizeRequestParams, result=DeviceAuthorizeResult,
               doc="Ask (or, with Always allow, grant at once) before a tool call acts on the user's computer.")
server_request("device.exec", params=DeviceExecRequestParams, result=DeviceExecResult,
               doc="Run one shell script on the user's computer under a grant device.authorize minted.")
server_request("device.cancel", params=DeviceCancelRequestParams, result=DeviceCancelResult,
               doc="Kill a running device.exec (its whole process tree).")
server_request("device.release", params=DeviceReleaseRequestParams, result=DeviceReleaseResult,
               doc="Drop a once-grant when its tool call ends.")


# ── withdrawal ────────────────────────────────────────────────────────────────────────────────


class RequestCancelReason(WireEnum):
    timeout = "timeout"
    interrupted = "interrupted"
    shutdown = "shutdown"
    resolved = "resolved"
    session_closed = "session_closed"


class RequestCancelPayload(Payload):
    id: str
    method: str
    reason: str  # a RequestCancelReason value; callers in approval/gate may pass their own wording


event("request.cancel", RequestCancelPayload,
      doc="The backend withdrew an open server→client request; clear the matching card only.")
