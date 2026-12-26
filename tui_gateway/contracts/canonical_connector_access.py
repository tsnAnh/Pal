from __future__ import annotations

from typing import Literal

from pydantic import Field

from .base import Params, Result
from .registry import canonical_method

BOT_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$"
CONNECTOR_PATTERN = r"^[a-z0-9][a-z0-9_-]{0,63}$"


class ConnectorAccessBotRow(Result):
    bot: str
    name: str
    all_apps: bool
    allowed_count: int
    connected_count: int


class ConnectorAccessBotsParams(Params):
    pass


class ConnectorAccessBotsResult(Result):
    readable: bool
    bots: list[ConnectorAccessBotRow]


class ConnectorAccessSetAllParams(Params):
    bot: str = Field(pattern=BOT_PATTERN)
    all_apps: bool


class ConnectorAccessGetParams(Params):
    connector: str = Field(pattern=CONNECTOR_PATTERN)


class ConnectorAccessGrantRow(Result):
    bot: str
    name: str
    allowed: bool
    all_apps: bool


class ConnectorAccessGetResult(Result):
    readable: bool
    connector: str
    name: str
    connected: bool
    bots: list[ConnectorAccessGrantRow]


class ConnectorAccessSetParams(ConnectorAccessGetParams):
    bot: str = Field(pattern=BOT_PATTERN)
    allowed: bool


class ConnectorAccessAnswerParams(Params):
    session_id: str = Field(min_length=1)
    prompt_id: str = Field(min_length=1)
    decision: Literal["allow", "deny"]


class ConnectorAccessAnswerResult(Result):
    status: Literal["allowed", "denied", "not_connected", "already_resolved"]


canonical_method("connectors.access.bots", params=ConnectorAccessBotsParams, result=ConnectorAccessBotsResult,
                 doc="Every bot with its all-apps switch, how many connected apps it may use and how many are connected. "
                     "readable false: the permissions could not be read, so every bot is refused every app.")
canonical_method("connectors.access.bots.set_all", params=ConnectorAccessSetAllParams, result=ConnectorAccessBotRow,
                 doc="Turn all apps on or off for one bot. On covers apps connected later. Off returns the bot to the apps "
                     "allowed one by one before.")
canonical_method("connectors.access.get", params=ConnectorAccessGetParams, result=ConnectorAccessGetResult,
                 doc="Which bots may use one app. allowed is the effective answer; all_apps says it comes from the switch.")
canonical_method("connectors.access.set", params=ConnectorAccessSetParams, result=ConnectorAccessGetResult,
                 doc="Allow or stop one app for one bot. Stopping an app for a bot with all apps on turns that switch off "
                     "and keeps its other connected apps allowed. A waiting permission card of the bot settles by itself.")
canonical_method("connectors.access.answer", params=ConnectorAccessAnswerParams, result=ConnectorAccessAnswerResult,
                 doc="The owner's answer to a permission card (form.request with form_kind permission). not_connected: "
                     "nothing changed, the card stays and the app opens the setup steps; the card settles as allowed once "
                     "the app is connected from that bot. form.settled carries status allowed or denied.")
