import json
from pathlib import Path
from urllib.parse import urlsplit

from hermes_constants import get_hermes_home
from bots.desktop import lease, runtime
from browser import desktop_profile
from bots.roster_probe import _is_bot_managed
from tools.registry import registry, tool_error


def request_handback_tool(reason: str, url: str = "", task_id: str = "") -> str:
    cleaned = " ".join(str(reason or "").split())
    if not cleaned:
        return tool_error("reason is required: say in one short sentence what the person needs to do.")
    page = str(url or "").strip()
    if page and (urlsplit(page).scheme not in ("http", "https") or not urlsplit(page).netloc):
        return tool_error("url must be the full http(s) address of the page the step is on.")
    if (not_started := runtime.ensure_started_for_tool()) is not None:
        return tool_error(f"Your computer's screen could not start, so the person cannot take it over now: {not_started}")
    pending = lease.request_handback(cleaned, url=page, task_id=task_id)
    desktop_profile.open_ask_page()
    return json.dumps({
        "success": True,
        "status": "waiting_for_person",
        "reason": pending.ask,
        "requested_at": pending.ask_at,
        "person_in_control": pending.holder == lease.HUMAN,
        "next": (
            "End your turn now with one short line telling the person what you need. Do not touch the "
            "screen or retry the step. They will message you when they are done."
        ),
    }, ensure_ascii=False)


def check_request_handback() -> bool:
    return _is_bot_managed(Path(get_hermes_home()))


REQUEST_HANDBACK_SCHEMA = {
    "name": "request_handback",
    "description": (
        "Hand your computer to the person for a step only a human can do. Such steps are signing in (password, SSO, "
        "passkey), a CAPTCHA or bot check, a code sent to another device, an identity check, or a site that blocks "
        "automation. Never try to bypass, solve or work around such a step. First open the page in your browser and do "
        "everything before that step, then call this and end your turn with one short line. The chat shows the person "
        "an Open computer button; while they have control your screen actions are refused, and when they finish they "
        "message you to continue from where you stopped. A sign-in they do there stays, for you and their other bots."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "reason": {
                "type": "string",
                "description": (
                    "One short sentence naming the step, shown to the person, e.g. "
                    "'Sign in to Example to continue'."
                ),
            },
            "url": {
                "type": "string",
                "description": "The page the step is on, so it is in front of them when they open your computer.",
            },
        },
        "required": ["reason"],
    },
}


registry.register(
    name="request_handback", toolset="browser", schema=REQUEST_HANDBACK_SCHEMA,
    handler=lambda args, **kw: request_handback_tool(reason=args.get("reason", ""), url=args.get("url", ""),
                                                task_id=str(kw.get("task_id") or "")),
    check_fn=check_request_handback, emoji="🖐️",
)
