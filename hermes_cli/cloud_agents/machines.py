"""The install account's machine listing and the re-list that feeds the sync.

Listings are cached in this process by account id; re-lists are single-flight (concurrent re-lists of
one account share one portal listing). A Nous sign-in completed on this gateway lists on its own
(:func:`list_in_background`). Every successful listing runs
:func:`hermes_cli.cloud_agents.sync.reconcile`; a failed one keeps the last good machines and changes
no row. The re-list thread runs with the caller's context copied (profile scope bound): it reads
only the install bearer it was handed and the root connections store.

Every caller (start, the relay, sign-in) lists through :func:`relist`, and listings are
ordered by when they STARTED: a listing lands (rows, cached machines, error) only while no listing
that started after it has landed for the account, checked under the registry lock its rows are
written under. An older listing that finishes last changes nothing.

An install account that disappears (``accounts.settle_install``: the profile signed out, or its login
is now another person or team) is detached (``sync.detach_account``): its auto rows go and rows it
adopted lose the ids, so the next account that lists the same machine adopts them again. Every
install listing settles it.
"""

from __future__ import annotations

import concurrent.futures
import logging
import time
from dataclasses import replace
from typing import Any, Optional

from agent.memory_provider import spawn_context_thread
from hermes_cli import gateway_connections as store
from hermes_cli.cloud_agents import accounts, portal, state, sync
from hermes_cli.cloud_agents.accounts import Account
from hermes_cli.cloud_agents.portal import CloudAgentsError, Session
from hermes_cli.cloud_agents.self_id import SelfIdentity, own_identity
from hermes_cli.cloud_agents.state import AccountListing, SCOPE_MESSAGE, SCOPE_REFUSED, SCOPE_REQUIRED

logger = logging.getLogger(__name__)

STALE_AFTER_S = 60.0
#: The longest a caller waits on a re-list it needs the answer of (one portal listing).
RELIST_WAIT_S = 20.0
_SCOPE_MESSAGE = SCOPE_MESSAGE


def note_refusal(account_id: str, exc: CloudAgentsError, session: Optional[Session] = None) -> None:
    """Remember what a portal refusal says about *account_id* (no exchange, or no Cloud scope).
    With *session* (a refused machine-pass exchange), the refused login is remembered too."""
    state.store.note_refusal(account_id, exc, session)


def pass_refused(account_id: str, session: Session) -> bool:
    """The portal refused a machine pass to this login grant (it lacks the Cloud scope)."""
    return state.store.pass_refused(account_id, session)


def listing(account_id: str) -> AccountListing:
    return state.store.listing(account_id)


def _rekeyed(account: Account, org: Optional[dict]) -> Account:
    """The install account once its listing names its team (its token may carry no org claim)."""
    if not org:
        return account
    accounts.remember_install_org(account.user_id, org)
    return replace(account, id=accounts.account_key(account.user_id, org["id"]), org=org)


def _settle_install(install: Optional[Account]) -> None:
    gone = accounts.settle_install(install)
    if gone is not None:
        sync.detach_account(gone)
        forget(gone)


def ingest(account: Account, body: dict[str, Any], is_self: SelfIdentity, seq: int) -> Account:
    """Record successful ``discover`` answer *seq* and sync its machines; the (re-keyed) account."""
    account = _rekeyed(account, body.get("org"))
    _settle_install(account)  # the account this login replaces lets go of its rows first
    machines = tuple(body.get("agents") or ())
    team = ((body.get("org") or account.org or {}).get("name")) or ""
    # Signed out while this listing was in flight, or a newer listing landed first: its answer
    # saves no row and no listing.
    sync.reconcile(sync.Listing(account.id, team, machines), is_self.matches,
                   lambda: accounts.is_held(account) and state.store.claim_seq(account.id, seq), complete=True)
    if accounts.is_held(account):
        state.store.store_listing_if_newest(
            account.id,
            seq,
            AccountListing(machines=machines, org=body.get("org") or account.org, listed_at=time.time(), seq=seq),
            clear_listing_scope_refusal=True,
        )
    return account


def relist(account: Account, session: Session, is_self: SelfIdentity) -> Account:
    """List *account*'s machines now. A failure is recorded on its listing, never raised; a listing
    that a later-started one has overtaken changes nothing."""
    seq = state.store.next_seq()
    state.store.set_listing(account.id, replace(listing(account.id), loading=True))
    try:
        body = portal.discover(session)
        if body.get("needsOrgSelection"):
            raise CloudAgentsError("This sign-in is not pinned to one team. Sign in again.", 409,
                                   "org_selection_required")
        return ingest(account, body, is_self, seq)
    except CloudAgentsError as exc:
        note_refusal(account.id, exc)
        scope = exc.code == SCOPE_REFUSED
        if accounts.is_held(account):
            state.store.store_listing_if_newest(account.id, seq, replace(
                listing(account.id), loading=False, error=_SCOPE_MESSAGE if scope else str(exc),
                error_code=SCOPE_REQUIRED if scope else exc.code))
        return account
    except (store.ConnectionStoreError, store.ConnectionStoreBusy) as exc:
        state.store.store_listing_if_newest(
            account.id, seq, replace(listing(account.id), loading=False, error=str(exc), error_code=None)
        )
        return account


def _start_relist(account: Account, session: Session, is_self: SelfIdentity) -> concurrent.futures.Future[Any]:
    return state.store.submit_relist(account.id, lambda: relist(account, session, is_self))


def relist_now(account: Account, session: Session, is_self: SelfIdentity) -> None:
    """Re-list *account* and wait for it, joining a re-list already running for it."""
    future = _start_relist(account, session, is_self)
    concurrent.futures.wait([future], timeout=RELIST_WAIT_S)


def start_discovery(name: str) -> None:
    """Boot, sign-in and pool claim must not wait for a login refresh or depend on Portal."""
    def discover() -> None:
        try:
            list_in_background()
        except (OSError, ValueError, RuntimeError) as exc:
            logger.warning("Hermes Cloud machines were not listed (%s)", type(exc).__name__)

    try:
        spawn_context_thread(discover, name=name).start()
    except RuntimeError:
        logger.warning("Could not start Cloud machine discovery")


def list_in_background(is_self: Optional[SelfIdentity] = None) -> None:
    """Resolve the install login under the default profile and queue its listing.

    Resolving the login can block on a refresh. Use start_discovery on a request or event loop.
    """
    with accounts.default_scope():
        for account, session in accounts.sessions(fresh=True):
            _start_relist(account, session, is_self or own_identity())


def forget(account_id: str) -> None:
    state.store.forget_account(account_id)
