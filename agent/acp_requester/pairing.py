"""One-time private pairing confirmed at both ends with stdlib HMAC.

The hub shows ``code`` privately to its user, who types it on the requester device. Both ends mix it
with their nonces: a hub that does not know the code derives a different short code and a MAC the
requester rejects, and the confirmation MACs bind each end to the same scope and nonces."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from collections.abc import Callable

from agent.acp_requester.consent import ConsentPrompt, require_yes
from agent.acp_requester.grants import GrantStore
from agent.acp_requester.models import BridgeDenied, DenyReason, Grant, GrantScope

Clock = Callable[[], float]

PAIRING_TTL_SECONDS = 300


def new_pairing_code() -> str:
    return secrets.token_urlsafe(16)


def code_digest(code: str) -> str:
    return hashlib.sha256(b"pairing-code\x1f" + code.encode()).hexdigest()


def _mac(
    code: str, label: str, scope: GrantScope, device_nonce: str, hub_nonce: str
) -> bytes:
    message = b"\x1e".join(
        (label.encode(), scope.canonical(), device_nonce.encode(), hub_nonce.encode())
    )
    return hmac.new(code.encode(), message, hashlib.sha256).digest()


def derive_sas(code: str, scope: GrantScope, device_nonce: str, hub_nonce: str) -> str:
    digest = _mac(code, "sas", scope, device_nonce, hub_nonce)
    return f"{int.from_bytes(digest[:4], 'big') % 1_000_000:06d}"


def hub_confirmation_mac(
    code: str, scope: GrantScope, device_nonce: str, hub_nonce: str
) -> str:
    return _mac(code, "hub-confirm", scope, device_nonce, hub_nonce).hex()


def device_confirmation_mac(
    code: str, scope: GrantScope, device_nonce: str, hub_nonce: str
) -> str:
    return _mac(code, "device-confirm", scope, device_nonce, hub_nonce).hex()


class PairingSession:
    def __init__(
        self,
        scope: GrantScope,
        code: str,
        clock: Clock,
        ttl: float = PAIRING_TTL_SECONDS,
    ) -> None:
        self._scope = scope
        self._code = code
        self._clock = clock
        self._deadline = clock() + ttl
        self._device_nonce = secrets.token_bytes(16).hex()
        self._hub_nonce: str | None = None
        self._confirmed_locally = False
        self._hub_confirmed = False

    @property
    def device_nonce(self) -> str:
        return self._device_nonce

    def receive_hub_hello(self, hub_nonce: str) -> None:
        if self._hub_nonce is not None or not hub_nonce:
            raise BridgeDenied(DenyReason.PAIRING_FAILED, "hello")
        self._hub_nonce = hub_nonce

    def _nonces(self) -> tuple[str, str]:
        if self._hub_nonce is None:
            raise BridgeDenied(DenyReason.PAIRING_FAILED, "no hub hello")
        return self._device_nonce, self._hub_nonce

    def _check_live(self) -> None:
        if self._clock() >= self._deadline:
            raise BridgeDenied(DenyReason.PAIRING_FAILED, "expired")

    def sas(self) -> str:
        return derive_sas(self._code, self._scope, *self._nonces())

    def confirm_locally(self, prompt: ConsentPrompt) -> str:
        self._check_live()
        sas = self.sas()
        require_yes(
            lambda: prompt.confirm_pairing(self._scope, sas), DenyReason.PAIRING_FAILED
        )
        self._confirmed_locally = True
        return device_confirmation_mac(self._code, self._scope, *self._nonces())

    def accept_hub_confirmation(self, mac: str) -> None:
        self._check_live()
        expected = hub_confirmation_mac(self._code, self._scope, *self._nonces())
        if not hmac.compare_digest(expected.encode(), mac.encode()):
            raise BridgeDenied(DenyReason.PAIRING_FAILED, "hub confirmation")
        self._hub_confirmed = True

    def finish(self, store: GrantStore) -> Grant:
        self._check_live()
        if not (self._confirmed_locally and self._hub_confirmed):
            raise BridgeDenied(DenyReason.PAIRING_FAILED, "not confirmed at both ends")
        if not store.mark_pairing_code_used(code_digest(self._code)):
            raise BridgeDenied(DenyReason.PAIRING_FAILED, "code already used")
        key = _mac(self._code, "grant-key", self._scope, *self._nonces())
        grant = Grant(
            grant_id=f"g_{secrets.token_hex(12)}",
            scope=self._scope,
            key=key,
            created_at=self._clock(),
        )
        store.add(grant)
        return grant
