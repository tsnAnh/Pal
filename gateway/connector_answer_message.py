from __future__ import annotations

from tools.connector_access.origin import Ask, Origin
from tools.connector_access.requests import Outcome, Request

HEADER = "[Answer from the owner about an app you asked for]"
_ANSWERS = {
    Outcome.ALLOWED: "allowed. You may use {name} from now on, until the owner turns it off.",
    Outcome.DENIED: "denied. Do not use {name} and do not ask for it again unless the owner brings it up.",
}
_NEXT = {
    Outcome.ALLOWED: ("Continue the work that was waiting on this now. It is not an approval to send, publish, buy or "
                      "delete anything."),
    Outcome.DENIED: "Finish that work without it if you can, and say plainly what is left undone.",
}
_ASKED_IN = {
    Origin.CHAT: "this chat", Origin.CRON: "the scheduled job \"{label}\"", Origin.BOT: "a message from the bot {label}",
    Origin.MESSAGING: "a {label} chat",
}
_KEEP_HERE = "Work that came from another chat: finish it here and do not mention this request in the other chat."


def asked_in(ask: Ask) -> str:
    return _ASKED_IN[ask.origin].format(label=" ".join(ask.label.split()))


def compose(request: Request, outcome: Outcome) -> str:
    lines = [HEADER, f"Request id: {request.prompt_id}", f"App: {request.name} ({request.connector})",
             f"Asked during: {'; '.join(dict.fromkeys(asked_in(ask) for ask in request.asks))}",
             f"Why you asked: {request.reason}", f"Answer: {_ANSWERS[outcome].format(name=request.name)}", _NEXT[outcome]]
    if any(ask.origin is Origin.MESSAGING for ask in request.asks):
        lines.append(_KEEP_HERE)
    return "\n".join(lines)
