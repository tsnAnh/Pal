import logging

from .method_ctx import HandlerRegistry, bind_module

logger = logging.getLogger(__name__)
_registry = HandlerRegistry()
method = _registry.method

_DIAG_OWNER_ONLY = 4403
_TRANSPORT_METHODS = frozenset({"gateway.ping"})


def _diag_refusal(rid):
    from tui_gateway.ws_legacy_fallback import connection_profile_home
    if connection_profile_home() is not None:
        return _err(rid, _DIAG_OWNER_ONLY, "Only the owner can use diagnostics", data={"reason": "owner_only"})
    return None


def _problem_invalid(rid, field: str):
    return _err(rid, 4000, f"invalid params: {field}", data={"reason": "invalid_params", "field": field})


def _parse_problem_params(rid, model, params: dict):
    from pydantic import ValidationError
    try:
        return model.model_validate(params), None
    except ValidationError as exc:
        return None, _problem_invalid(rid, ".".join(str(p) for p in exc.errors()[0]["loc"]) or "params")


def _problem_report(rid, parsed):
    import base64
    from gateway import problem_reports
    chat = parsed.black_box.chat if parsed.include_chat else None
    sized = (("sentence", parsed.sentence, None), ("device", parsed.device, None),
             ("app_version", parsed.app_version, None),
             ("black_box.body", parsed.black_box.body, problem_reports.MAX_BLACK_BOX_BYTES),
             ("black_box.chat", chat or "", problem_reports.MAX_CHAT_BYTES))
    for field, text, limit in sized:
        try:
            size = len(text.encode())
        except UnicodeEncodeError:
            return None, _problem_invalid(rid, field)
        if limit is not None and size > limit:
            return None, _problem_invalid(rid, field)
    screenshot = None
    if parsed.screenshot is not None:
        try:
            screenshot = base64.b64decode(parsed.screenshot, validate=True)
        except ValueError:
            return None, _problem_invalid(rid, "screenshot")
        if (len(screenshot) > problem_reports.MAX_SCREENSHOT_BYTES
                or not screenshot.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff"))):
            return None, _problem_invalid(rid, "screenshot")
    problem = None if parsed.problem is None else problem_reports.Problem(**parsed.problem.model_dump())
    return problem_reports.Report(
        key=parsed.key, sentence=parsed.sentence, device=parsed.device, app_version=parsed.app_version,
        black_box_version=parsed.black_box.version, black_box=parsed.black_box.body, chat=chat,
        screenshot=screenshot, problem=problem), None


def _problem_storage_failure(rid, exc: Exception):
    logger.warning("problem report storage failed (%s)", type(exc).__name__)
    return _err(rid, 5001, "storage_unavailable", data={"reason": "internal"})


def _announce_problem_reports() -> None:
    import sqlite3
    from gateway import problem_reports
    from hermes_cli.plugins import has_hook, invoke_hook
    try:
        with _session_profile_runtime_scope({"profile_home": None}):
            if not has_hook("on_problem_report"):
                return
            problem_reports.announce(lambda number: any(invoke_hook("on_problem_report", report=number)))
    except (sqlite3.Error, OSError) as exc:
        logger.warning("could not announce problem reports (%s)", type(exc).__name__)


@method("diag.recent")
def _(rid, params: dict) -> dict:
    if refusal := _diag_refusal(rid):
        return refusal
    import sqlite3
    from gateway import diag_ledger
    minutes = min(max(int(params.get("minutes", 10)), 1), 10080)
    limit = min(max(int(params.get("limit", 50)), 1), 200)
    try:
        faults = diag_ledger.recent(minutes=minutes, limit=limit, method=params.get("method") or None)
    except (sqlite3.Error, OSError) as exc:
        logger.warning("could not read the failure ledger (%s)", type(exc).__name__)
        return _err(rid, 5001, "storage_unavailable", data={"reason": "internal"})
    return _ok(rid, {"faults": faults})


@method("diag.report")
def _(rid, params: dict) -> dict:
    if refusal := _diag_refusal(rid):
        return refusal
    from gateway import diag_trace
    reported = params["method"]
    if reported not in _contracts.METHODS and reported not in _contracts.CANONICAL_METHODS and reported not in _TRANSPORT_METHODS:
        return _err(rid, 4000, "invalid params: method", data={"reason": "invalid_params", "field": "method"})
    diag_trace.Trace(params["trace"], outer=False).write(
        {}, code=params.get("code"), reason=params["reason"], transport=current_transport(), scope="",
        source=params["source"], method=params["method"])
    return _ok(rid, {"recorded": True})


@method("diag.problem.send")
def _(rid, params: dict) -> dict:
    if refusal := _diag_refusal(rid):
        return refusal
    import sqlite3
    from gateway import problem_reports
    from tui_gateway.contracts.diag import DiagProblemSendParams
    parsed, refusal = _parse_problem_params(rid, DiagProblemSendParams, params)
    if refusal:
        return refusal
    report, refusal = _problem_report(rid, parsed)
    if refusal:
        return refusal
    try:
        number = problem_reports.submit(report)
    except (sqlite3.Error, OSError, problem_reports.RedactionUnavailable) as exc:
        return _problem_storage_failure(rid, exc)
    problem_reports.announce_soon(_announce_problem_reports)
    return _ok(rid, {"report": number})


@method("diag.problem.status")
def _(rid, params: dict) -> dict:
    if refusal := _diag_refusal(rid):
        return refusal
    import sqlite3
    from dataclasses import asdict
    from gateway import problem_reports
    from tui_gateway.contracts.diag import DiagProblemStatusParams
    parsed, refusal = _parse_problem_params(rid, DiagProblemStatusParams, params)
    if refusal:
        return refusal
    try:
        found = problem_reports.status(parsed.report)
    except (sqlite3.Error, OSError) as exc:
        return _problem_storage_failure(rid, exc)
    problem_reports.announce_soon(_announce_problem_reports)
    if found is None:
        return _err(rid, 4404, "No such report", data={"reason": "not_found"})
    return _ok(rid, asdict(found))


def register(server) -> None:
    bind_module(globals(), server, skip=("_",))
