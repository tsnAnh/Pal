from .method_ctx import HandlerRegistry, bind_module

_registry = HandlerRegistry()
method = _registry.method
_profile_scoped = _registry.profile_scoped


def _pr_status_connected(home) -> bool:
    bound = _skin_home_for(str(home))
    with _live_transports_lock:
        return any(getattr(peer, "skin_home", None) == bound for peer in _live_transports)


def _pr_status_changed(home, session_id: str) -> None:
    from hermes_constants import profile_name_for_home
    profile = profile_name_for_home(home) or "default"
    _broadcast_profile_event("pr.status.changed", {"profile": profile, "session_id": session_id}, profile)


@method("pr.status.list")
@_profile_scoped
def _(rid, params: dict) -> dict:
    from hermes_constants import get_hermes_home
    from tui_gateway import pr_status
    session_id = params.get("session_id")
    if not isinstance(session_id, str) or not session_id.strip():
        return _err(rid, 4002, "session_id required")
    stored_id = str((_sessions.get(session_id) or {}).get("session_key") or session_id)
    board = pr_status.get_board(_pr_status_connected, _pr_status_changed)
    board.start()
    try:
        return _ok(rid, board.list_status(get_hermes_home(), session_id, stored_id))
    except pr_status.GithubNotConnected:
        return _err(rid, 4180, "GitHub is not connected for this bot")


def register(server) -> None:
    bind_module(globals(), server, skip=("_",))
