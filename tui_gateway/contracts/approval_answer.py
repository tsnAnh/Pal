"""The answer side of an ``approval`` server request on the tui_gateway wire (TUI, hosted rooms).

``redacted`` is the request as it goes out; ``deny_reason`` turns a client's answer into the
optional field ``resolve_gateway_approval`` takes."""


def deny_reason(answer: dict) -> dict:
    """``{"reason": ...}`` when the answer carries the user's typed deny reason (a folder or site
    card), else nothing: ``resolve_gateway_approval`` relays it to the agent in the BLOCKED message."""
    reason = answer.get("reason")
    return {"reason": reason} if isinstance(reason, str) and reason.strip() else {}


def redacted(payload: dict) -> dict:
    """``payload`` with every text a client renders redacted like the command: the description too
    (consent prompts carry MCP/vault text)."""
    from gateway.run import _redact_approval_command
    payload.update({k: _redact_approval_command(payload[k])
                    for k in ("command", "description", "path", "host", "label", "risk") if k in payload})
    if "effect" in payload:
        from tools.connectors.effects import redact_effect
        payload["effect"] = redact_effect(payload["effect"])
    return payload
