from __future__ import annotations

from typing import Literal

from pydantic import Field

from .base import Params, Payload, Result, WireEnum
from .registry import canonical_method, event

AUTH_REQUEST_ID_PATTERN = r"^[A-Za-z0-9-]{8,64}$"


class AuthReason(WireEnum):
    MISSING = "missing"
    EXPIRED = "expired"
    REVOKED = "revoked"


class AuthFlow(WireEnum):
    DEVICE_CODE = "device_code"
    OAUTH = "oauth"
    API_KEY = "api_key"
    HEADER = "header"
    MANUAL = "manual"
    OAUTH_PASTE = "oauth_paste"


class AuthOutcome(WireEnum):
    SIGNED_IN = "signed_in"
    FAILED = "failed"
    DECLINED = "declined"
    TIMED_OUT = "timed_out"


class AuthRequiredPayload(Payload):
    request_id: str
    service: str
    service_name: str
    bot: str
    bots: list[str]
    reason: AuthReason
    flow: AuthFlow
    user_code: str | None = None
    verification_uri: str | None = None
    expires_in: int | None = None
    server: str | None = None
    signin_on: Literal["owner_app"] | None = None


event("auth.required", AuthRequiredPayload,
      doc="A bot's tool call failed because a credential for service is missing, expired or revoked. Show one "
          "sign-in dialog per service: a repeat with the same request_id lists more waiting bots. device_code "
          "carries user_code and verification_uri to open in the system browser; oauth is started with "
          "auth.signin; api_key and header ask for one masked credential for the service: answer with "
          "auth.submit_credential (the value travels only in that request); oauth_paste carries the "
          "authorization URL in verification_uri (open it in the system browser; it ends on an address that "
          "cannot load) and is finished by pasting that address with auth.submit_callback from any app; "
          "manual has no in-app sign-in. "
          "signin_on owner_app: the sign-in cannot run on the gateway host; the app on any of the owner's "
          "devices runs the sign-in and hands the tokens over with auth.submit_oauth_tokens (auth.signin only "
          "acknowledges). "
          "The payload never carries a credential.")


class AuthResolvedPayload(Payload):
    request_id: str
    outcome: AuthOutcome
    reason: str | None = None


event("auth.resolved", AuthResolvedPayload,
      doc="The sign-in request ended: signed_in (the waiting calls retry), failed, declined or timed_out. reason is "
          "the provider's failure in plain words when the flow has one; it never carries a credential.")


class AuthSigninParams(Params):
    request_id: str = Field(pattern=AUTH_REQUEST_ID_PATTERN)


class AuthSigninResult(Result):
    recorded: bool
    authorization_url: str | None = None


canonical_method("auth.signin", params=AuthSigninParams, result=AuthSigninResult,
                 doc="The user chose Sign in on an auth.required request. For oauth the gateway starts the flow "
                     "and returns authorization_url to open in the system browser; for device_code it only "
                     "acknowledges (the gateway is already polling). recorded is false for an unknown, finished "
                     "or foreign request.")


class AuthDeclineParams(Params):
    request_id: str = Field(pattern=AUTH_REQUEST_ID_PATTERN)


class AuthDeclineResult(Result):
    recorded: bool


canonical_method("auth.decline", params=AuthDeclineParams, result=AuthDeclineResult,
                 doc="The user chose Not now on an auth.required request; the waiting bots are told the user "
                     "declined sign-in.")


class AuthCredentialOutcome(WireEnum):
    STORED = "stored"
    FAILED = "failed"
    REJECTED = "rejected"


class AuthSubmitCredentialParams(Params):
    request_id: str = Field(pattern=AUTH_REQUEST_ID_PATTERN)
    value: str = Field(min_length=1, max_length=4096, repr=False)


class AuthSubmitCredentialResult(Result):
    outcome: AuthCredentialOutcome


canonical_method("auth.submit_credential", params=AuthSubmitCredentialParams, result=AuthSubmitCredentialResult,
                 doc="The user typed the credential for an api_key or header auth.required request. The gateway "
                     "saves it in the requesting profile's secret store and resolves the request; the value is never "
                     "echoed, logged, broadcast or shown to the model. stored: saved and the waiting calls retry. "
                     "failed: not saved (invalid value or store error), the same request may be answered again. "
                     "rejected: unknown, finished, foreign, mis-scoped or already answered request; nothing stored.")


class AuthSubmitCallbackParams(Params):
    request_id: str = Field(pattern=AUTH_REQUEST_ID_PATTERN)
    value: str = Field(min_length=1, max_length=4096, repr=False)


class AuthSubmitCallbackResult(Result):
    outcome: AuthCredentialOutcome
    reason: str | None = None


canonical_method("auth.submit_callback", params=AuthSubmitCallbackParams, result=AuthSubmitCallbackResult,
                 doc="The user pasted the address the browser ended on for an oauth_paste auth.required request. "
                     "The gateway, which holds the PKCE verifier, checks the address, the state and the code, "
                     "exchanges it and stores the credential in the requesting profile; the pasted text is never "
                     "echoed, logged or kept. stored: signed in. failed: reason says in plain words what to fix; "
                     "the same request may be answered again unless auth.resolved already ended it (declined "
                     "on the provider's page, expired, exchange refused). rejected: unknown, finished, foreign "
                     "or already used request; nothing stored.")


class AuthBeginOutcome(WireEnum):
    STARTED = "started"
    UNSUPPORTED = "unsupported"
    REFUSED = "refused"
    UNAVAILABLE = "unavailable"


class AuthBeginParams(Params):
    service: str = Field(pattern=r"^provider:[a-z0-9][a-z0-9._-]{0,63}$")


class AuthBeginResult(Result):
    outcome: AuthBeginOutcome
    request_id: str | None = None
    reason: str | None = None


canonical_method("auth.begin", params=AuthBeginParams, result=AuthBeginResult,
                 doc="The user chose to sign in to a model provider from Settings, before any call failed. The "
                     "gateway opens the same auth.required request a failed call would (api_key or device_code) "
                     "and returns its request_id; the answer then flows through auth.submit_credential / "
                     "auth.signin / auth.decline and ends with auth.resolved. unsupported: the provider cannot "
                     "be set up from an app (reason says why). refused: this connection may not change that "
                     "credential. unavailable: the provider sign-in could not start or no connected app can show the prompt.")


class AuthSubmitOauthTokensParams(Params):
    service: str = Field(pattern=r"^mcp:[a-z0-9][a-z0-9._-]{0,63}(:[a-z0-9][a-z0-9-]{0,31})?$")
    client_id: str = Field(min_length=1, max_length=512)
    redirect_uri: str = Field(min_length=1, max_length=2048)
    token_endpoint: str = Field(min_length=1, max_length=2048)
    issuer: str = Field(min_length=1, max_length=2048)
    access_token: str = Field(min_length=1, max_length=8192, repr=False)
    refresh_token: str | None = Field(default=None, min_length=1, max_length=8192, repr=False)
    expires_in: int | None = Field(default=None, ge=1)
    scope: str | None = Field(default=None, max_length=1024)
    token_type: str | None = Field(default=None, max_length=32)


class AuthSubmitOauthTokensResult(Result):
    ok: bool
    reason: str | None = None


canonical_method("auth.submit_oauth_tokens", params=AuthSubmitOauthTokensParams, result=AuthSubmitOauthTokensResult,
                 doc="The owner signed in to an MCP server on their own computer (auth.required signin_on "
                     "owner_app) and hands over the public client it registered and the tokens. The gateway "
                     "stores them for the connecting profile, connects the server and ends any waiting sign-in "
                     "request as signed_in. service is mcp:<slug>:<account> for one account of a connector; a bare "
                     "mcp:<slug> from an older app lands in the connector's only account (the first one is named "
                     "default) and ends that account's waiting request. "
                     "Public clients only: a client_secret is not accepted. The tokens are "
                     "never echoed, logged or shown to the model. ok false names why in reason: not_oauth_service, "
                     "server_mismatch, invalid_request, invalid_account, account_required or save_failed.")
