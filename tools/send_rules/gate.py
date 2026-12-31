from __future__ import annotations

import logging
import threading
import time
from collections.abc import Mapping
from typing import Optional

from gateway.session_context import current_turn_event, get_session_env
from hermes_constants import get_hermes_home
from approval import context as approval_context, notify_lease
from tools import outbound_send_grant
from tools.approval_card_text import owner_language, rule_line
from approval.context import get_current_session_key
from tools.details_bubble import post_line
from tools.mcp_action_gate import approver_present
from tools.owner_decisions.capture import is_owner_actor
from tools.send_rules import platform_grants, store, turn_order
from tools.send_rules.destination import Destination, destination_of, platform_of_send
from tools.skill_provenance import is_background_review

logger = logging.getLogger(__name__)

_MAX_LABEL_CHARS = 200
_passes_lock = threading.Lock()
_passes: dict[tuple[str, ...], float] = {}


def _owner_typed_this_turn() -> bool:
    if not approver_present() or is_background_review():
        return False
    from gateway.session_ingress import admission_author  # importable whenever a viewer turn is running
    if (admission_author.get() or {}).get("is_bot"):
        return False
    return not getattr(current_turn_event(), "carries_member_content", False)


def owner_turn_destination(tool_name: str, args: Mapping,
                           identity: Optional[Mapping] = None) -> Optional[Destination]:
    return destination_of(tool_name, args, identity) if _owner_typed_this_turn() else None


def _is_full_access_actor(platform: str, actor: str) -> bool:
    from gateway.audience.model import AudiencePolicy
    from hermes_cli.config import read_raw_config_readonly
    platforms = read_raw_config_readonly().get("platforms")
    block = platforms.get(platform) if isinstance(platforms, dict) else None
    policy = AudiencePolicy.from_config(block.get("audience") if isinstance(block, dict) else None)
    return bool(actor) and policy.grants_full_access(actor)


def _typed_by_someone_else(event: object) -> bool:
    if event is None or getattr(event, "internal", False):
        return False
    platform, actor = get_session_env("HERMES_SESSION_PLATFORM"), get_session_env("HERMES_SESSION_ACTOR_ID")
    return (bool(platform)
            and not approval_context._is_unattended_platform_approval_context()
            and not is_owner_actor(actor) and not _is_full_access_actor(platform, actor))


def _owner_lane() -> bool:
    """A turn the owner's own bot runs for them (a routine, a webhook wake, a Slack chat), as opposed to one
    steered by a member's words, another person allowed in the chat, a peer agent, a review agent or a delegated child."""
    from agent.delegation_context import is_delegated_child_context
    from gateway.audience import Audience, audience_of_key
    from gateway.session_context import bound_session_key
    from gateway.session_ingress import admission_author
    if is_background_review() or is_delegated_child_context() or (admission_author.get() or {}).get("is_bot"):
        return False
    event = current_turn_event()
    return (not getattr(event, "carries_member_content", False) and not _typed_by_someone_else(event)
            and audience_of_key(bound_session_key()) is not Audience.MEMBER)


def stored_rule_destination(tool_name: str, args: Mapping, identity: Optional[Mapping] = None) -> Optional[Destination]:
    return destination_of(tool_name, args, identity) if _owner_lane() else None


def platform_granted(tool_name: str, args: Mapping) -> bool:
    """The owner's platform-wide grant: this bot sends to its connected Slack or Discord with no card, on every
    turn and to any one place. Only the owner switching it off ends it."""
    platform = platform_of_send(tool_name, args)
    return platform is not None and platform_grants.enabled(platform)


def _owner_can_still_answer() -> bool:
    """A routine or batch run has nobody in a chat to have picked or ordered anything; only its stored rules count."""
    return not approval_context._no_user_can_answer()


def covered_unattended(tool_name: str, args: Mapping, identity: Optional[Mapping] = None) -> bool:
    """Whether ``cleared_unattended`` would let this send through; nothing is spent or counted."""
    if platform_granted(tool_name, args):
        return True
    destination = stored_rule_destination(tool_name, args, identity)
    if destination is None:
        return False
    if _owner_can_still_answer() and outbound_send_grant.holds(tool_name, args):
        return True
    return covered_by_order_or_rule(tool_name, destination)


def covered_by_order_or_rule(tool_name: str, destination: Destination) -> bool:
    candidate = offer(tool_name, destination, destination.shown, "")
    if _owner_can_still_answer():
        return already_allowed(destination, candidate)
    try:
        return store.find(tool_name, destination.signature) is not None
    except (OSError, ValueError):
        return False


def cleared_unattended(tool_name: str, args: Mapping, identity: Optional[Mapping] = None, *, gate: str,
                       channel: str = "") -> bool:
    """Where no app can answer, the owner's earlier answers still hold: the pick on a clarify form, a saved rule
    and the order in the message that opened this turn, all read through the one ``cleared`` path the attended
    gates use, and only on a turn the owner's own bot runs. A routine reads its stored rule alone. Any other call that
    asks runs only on this turn's own live pick of it (``outbound_send_grant.redeem_live``)."""
    if platform_granted(tool_name, args):
        return True
    if _owner_lane() and _owner_can_still_answer() and outbound_send_grant.redeem_live(tool_name, args, gate=gate):
        return True
    destination = stored_rule_destination(tool_name, args, identity)
    if destination is None:
        return False
    if not _owner_can_still_answer():
        key = _pass_key(tool_name, destination)
        if gate == outbound_send_grant.MCP_GATE and _take_pass(key):
            return True
        if not allows(tool_name, destination.signature):
            return False
        if gate == outbound_send_grant.DRAFT_GATE:
            _leave_pass(key)
        return True
    if outbound_send_grant.redeem(tool_name, args, gate=gate):
        return True
    return cleared(tool_name, destination, destination.shown, channel, gate=gate)


def offer(tool_name: str, destination: Optional[Destination], recipient: str,
          channel: str) -> Optional[store.SendRuleCandidate]:
    label = " ".join(recipient.split())[:_MAX_LABEL_CHARS]
    if destination is None or recipient.strip() not in destination.known_as:
        return None
    return store.SendRuleCandidate(tool_name, destination.signature, label, f"Send to {label} via {channel}")


def _pass_key(tool_name: str, destination: Destination) -> tuple[str, ...]:
    return (notify_lease.scope(get_current_session_key()), str(store.rules_path()), tool_name, destination.signature,
            destination.call_digest)


def _leave_pass(key: tuple[str, ...]) -> None:
    now = time.monotonic()
    with _passes_lock:
        for stale in [k for k, expires in _passes.items() if expires <= now]:
            del _passes[stale]
        _passes[key] = now + outbound_send_grant.GATE_PASS_TTL_SECONDS


def _take_pass(key: tuple[str, ...]) -> bool:
    with _passes_lock:
        return _passes.pop(key, 0.0) > time.monotonic()


def allows(tool_name: str, destination: str) -> bool:
    """A rule file that cannot be used allows nothing, so the owner is asked."""
    try:
        if store.find(tool_name, destination) is None:
            return False
        rule = store.use(tool_name, destination)
    except (OSError, ValueError) as exc:
        logger.warning("send rules could not be used (%s); the owner is asked", type(exc).__name__)
        return False
    if rule is None:
        return False
    logger.info("send allowed by rule bot=%s destination=%s", rule.profile, rule.destination_label)
    return True


def _bot_name() -> str:
    from hermes_cli.profiles import read_profile_meta
    meta = read_profile_meta(get_hermes_home())
    return meta["bot_title"] or meta["display_name"] or store.current_profile()


def _save_standing_rule(candidate: store.SendRuleCandidate, channel: str) -> None:
    """The rule exists only once the owner has been told about it in the chat."""
    if not post_line(rule_line(owner_language(), _bot_name(), candidate.destination_label, channel)):
        logger.warning("send rule not saved: no chat line could be posted")
        return
    try:
        store.remember(candidate)
    except (OSError, ValueError) as exc:
        logger.warning("send rule not saved (%s); this send is still approved", type(exc).__name__)
        post_line(rule_line(owner_language(), _bot_name(), candidate.destination_label, channel, saved=False))


def _ordered(destination: Destination, candidate: store.SendRuleCandidate, channel: str) -> bool:
    turn = turn_order.current()
    if turn is None or not turn.spend(destination):
        return False
    logger.info("send allowed by owner order bot=%s destination=%s", store.current_profile(),
                candidate.destination_label)
    if turn.order.standing:
        _save_standing_rule(candidate, channel)
    return True


def _spend_bare_order() -> None:
    if (turn := turn_order.current()) is not None:
        turn.spend_if_bare()


def cleared(tool_name: str, destination: Optional[Destination], recipient: str, channel: str, *, gate: str) -> bool:
    """True when a saved rule or this turn's order lets the send through with no card. An order also needs the
    card to be able to show the destination. A send that passes both gates is cleared once: the draft gate leaves
    a short-lived pass for that exact call, which the action gate takes."""
    if destination is None:
        _spend_bare_order()
        return False
    key = _pass_key(tool_name, destination)
    if gate == outbound_send_grant.MCP_GATE and _take_pass(key):
        return True
    if allows(tool_name, destination.signature):
        _spend_bare_order()
    else:
        candidate = offer(tool_name, destination, recipient, channel)
        if candidate is None or not _ordered(destination, candidate, channel):
            _spend_bare_order()
            return False
    if gate == outbound_send_grant.DRAFT_GATE:
        _leave_pass(key)
    return True


def answered_on_card(tool_name: str, destination: Optional[Destination]) -> None:
    """The owner just answered the draft card, so a rule saved by that answer is not "used" at the action gate."""
    if destination is None:
        return
    try:
        saved = store.find(tool_name, destination.signature) is not None
    except (OSError, ValueError):
        return
    if saved:
        _leave_pass(_pass_key(tool_name, destination))


def already_allowed(destination: Optional[Destination], candidate: Optional[store.SendRuleCandidate]) -> bool:
    """Whether this send would need no card, without spending or counting anything."""
    if destination is None or candidate is None:
        return False
    try:
        if store.find(candidate.tool, destination.signature) is not None:
            return True
    except (OSError, ValueError):
        return False
    turn = turn_order.current()
    return turn is not None and turn.covers(destination)
