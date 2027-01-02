"""Persisted grants, the offer replay ledger and the authorizer that decides whether a hub offer may
even be shown to the requester."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import tempfile
import threading
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from agent.acp_requester.models import (
    BridgeDenied,
    DenyReason,
    Grant,
    GrantScope,
    RepoId,
    TaskOffer,
    parse_offer,
)

Clock = Callable[[], float]


def write_private_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w") as handle:
            json.dump(payload, handle, sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


def read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def _scope_to_json(scope: GrantScope) -> dict[str, str]:
    repo = scope.repo
    return {
        "bot_id": scope.bot_id,
        "platform": scope.platform,
        "workspace_id": scope.workspace_id,
        "user_id": scope.user_id,
        "device_id": scope.device_id,
        "host": repo.host,
        "owner": repo.owner,
        "name": repo.name,
        "forge_id": repo.forge_id,
    }


def _scope_from_json(raw: Mapping[str, str]) -> GrantScope:
    repo = RepoId(raw["host"], raw["owner"], raw["name"], raw["forge_id"])
    return GrantScope(
        raw["bot_id"],
        raw["platform"],
        raw["workspace_id"],
        raw["user_id"],
        raw["device_id"],
        repo,
    )


def _grant_to_json(grant: Grant) -> dict[str, Any]:
    return {
        "grant_id": grant.grant_id,
        "scope": _scope_to_json(grant.scope),
        "key": grant.key.hex(),
        "created_at": grant.created_at,
        "revoked_at": grant.revoked_at,
    }


def _grant_from_json(raw: Mapping[str, Any]) -> Grant:
    return Grant(
        grant_id=raw["grant_id"],
        scope=_scope_from_json(raw["scope"]),
        key=bytes.fromhex(raw["key"]),
        created_at=raw["created_at"],
        revoked_at=raw["revoked_at"],
    )


class GrantStore:
    """A corrupt file raises on open: starting empty would forget revocations and used pairing codes."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.Lock()
        raw = read_json(path, {"grants": [], "used_codes": []})
        self._grants = {g["grant_id"]: _grant_from_json(g) for g in raw["grants"]}
        self._used_codes = set(raw["used_codes"])

    def _persist(self) -> None:
        write_private_json(
            self._path,
            {
                "grants": [_grant_to_json(g) for g in self._grants.values()],
                "used_codes": sorted(self._used_codes),
            },
        )

    def add(self, grant: Grant) -> None:
        with self._lock:
            if grant.grant_id in self._grants:
                raise ValueError("grant id already exists")
            self._grants[grant.grant_id] = grant
            self._persist()

    def get(self, grant_id: str) -> Grant | None:
        with self._lock:
            return self._grants.get(grant_id)

    def revoke(self, grant_id: str, now: float) -> None:
        with self._lock:
            grant = self._grants.get(grant_id)
            if grant is None or not grant.active:
                return
            self._grants[grant_id] = replace(grant, revoked_at=now)
            self._persist()

    def active_grants(self) -> list[Grant]:
        with self._lock:
            return [g for g in self._grants.values() if g.active]

    def find_for_scope(self, scope: GrantScope) -> Grant | None:
        return next((g for g in self.active_grants() if g.scope == scope), None)

    def pairing_code_used(self, digest: str) -> bool:
        with self._lock:
            return digest in self._used_codes

    def mark_pairing_code_used(self, digest: str) -> bool:
        with self._lock:
            if digest in self._used_codes:
                return False
            self._used_codes.add(digest)
            self._persist()
            return True


class ReplayLedger:
    def __init__(self, path: Path, capacity: int = 4096) -> None:
        self._path = path
        self._lock = threading.Lock()
        seen = read_json(path, [])
        self._order: deque[tuple[str, str]] = deque(
            (offer_id, nonce) for offer_id, nonce in seen[-capacity:]
        )
        self._seen = set(self._order)
        self._capacity = capacity

    def claim(self, offer: TaskOffer) -> bool:
        key = (offer.offer_id, offer.nonce)
        with self._lock:
            if key in self._seen:
                return False
            self._order.append(key)
            self._seen.add(key)
            evicted = (
                self._order.popleft() if len(self._order) > self._capacity else None
            )
            try:
                write_private_json(self._path, [list(entry) for entry in self._order])
            except BaseException:
                self._order.pop()
                self._seen.discard(key)
                if evicted is not None:
                    self._order.appendleft(evicted)
                raise
            if evicted is not None:
                self._seen.discard(evicted)
            return True


@dataclass(frozen=True)
class AuthorizedOffer:
    offer: TaskOffer
    grant: Grant


def sign_offer(grant: Grant, offer_fields: TaskOffer) -> str:
    return hmac.new(grant.key, offer_fields.signed_bytes(), hashlib.sha256).hexdigest()


class OfferAuthorizer:
    def __init__(
        self,
        store: GrantStore,
        ledger: ReplayLedger,
        clock: Clock,
        max_ttl: float = 3600,
        skew: float = 60,
    ) -> None:
        self._store = store
        self._ledger = ledger
        self._clock = clock
        self._max_ttl = max_ttl
        self._skew = skew

    def authorize(self, raw: Mapping[str, Any]) -> AuthorizedOffer:
        offer = parse_offer(raw)
        grant = self._store.get(offer.grant_id)
        if grant is None:
            raise BridgeDenied(DenyReason.NO_GRANT)
        if not grant.active:
            raise BridgeDenied(DenyReason.REVOKED)
        if offer.scope != grant.scope:
            raise BridgeDenied(DenyReason.SCOPE_MISMATCH)
        if not hmac.compare_digest(
            sign_offer(grant, offer).encode(), offer.mac.encode()
        ):
            raise BridgeDenied(DenyReason.BAD_SIGNATURE)
        now = self._clock()
        if (
            offer.issued_at > now + self._skew
            or now >= offer.expires_at
            or offer.expires_at - offer.issued_at > self._max_ttl
        ):
            raise BridgeDenied(DenyReason.EXPIRED)
        if not self._ledger.claim(offer):
            raise BridgeDenied(DenyReason.REPLAYED)
        return AuthorizedOffer(offer, grant)
