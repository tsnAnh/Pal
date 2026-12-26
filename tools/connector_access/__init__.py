"""Which bot may use which connector, and the owner requests a refused call raises.

``record`` stores the permissions, ``upgrade`` fills them once for the bots an older install already had, ``grants``
holds the owner's changes, ``catalog`` names the connectors, ``hosted`` remembers which hosted apps are connected,
``origin`` tells which work asked, ``requests`` keeps what waits for the owner and ``gate`` decides one call.
"""
from tools.connector_access.gate import (
    Standing, Verdict, ask, held, hosted_refusal, known, listing, owner_connected, server_refusal)
from tools.connector_access.catalog import State, is_gated
from tools.connector_access.origin import round_text
from tools.connector_access.record import AccessUnreadable, BotAccess

__all__ = ["AccessUnreadable", "BotAccess", "Standing", "State", "Verdict", "ask", "held", "hosted_refusal", "is_gated",
           "known", "listing", "owner_connected", "round_text", "server_refusal"]
