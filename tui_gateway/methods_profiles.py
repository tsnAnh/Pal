"""Profile JSON-RPC handlers — the ws twin of the dashboard's /api/profiles (desktop plugins
only have the ws door), on the same `hermes_cli.profiles` primitives. Bodies are rebound onto
server.py's globals (method_ctx.bind_module) and use them bare; module-level names are published
onto server.py, so they must not collide with its globals.
"""

import contextlib
import logging

from hermes_cli.profiles_cache import yaml_scalar_to_json as _yaml_scalar_to_json
from .method_ctx import HandlerRegistry, bind_module

_registry = HandlerRegistry()
method = _registry.method

from tools.image_asset import ASSET_EXTS as _ASSET_EXTS  # iteration order is the on-disk lookup order for assets

_ASSET_ERROR_CODES = {"encoding": 4068, "size": 4069, "format": 4070}


def _profile_handler(name: str, code: int):
    """``@method(name)`` whose body's uncaught exception becomes ``_err(rid, code, str(e))``."""
    def deco(fn):
        def handler(rid, params: dict) -> dict:
            try:
                return fn(rid, params)
            except Exception as e:
                return _err(rid, code, str(e))
        return method(name)(handler)
    return deco


def _lazy(module, name):
    """Late-bound attribute lookup; ``__import__`` builtin on purpose (rebound bodies see only
    server.py globals, not this module's imports)."""
    return getattr(__import__(module, fromlist=[name]), name)


def _pin_profile_model(profile_dir, provider, model, base_url="") -> None:
    _lazy("hermes_cli.profile_provision", "write_profile_model")(
        profile_dir, provider, model, base_url=base_url)


def _model_provider_params(params) -> tuple:
    return str(params.get("model") or "").strip(), str(params.get("provider") or "").strip()


def _try(fn, default):
    """``fn()`` or ``default`` on any exception (best-effort sections must never fail each other)."""
    try:
        return fn()
    except Exception:
        return default


def _best_effort(fn) -> bool:
    return _try(lambda: (fn(), True)[1], False)


def _hermes_home_scope(path):
    from tui_gateway.launch_profile_policy import profile_config_scope
    return profile_config_scope(path, launch_home=_launch_home())


def _resolve_profile(rid, params):
    """``(name, profile_dir, err)``; err = 4063 (name required) / 4064 (not found) response."""
    name = str(params.get("name") or "").strip()
    if not name:
        return name, None, _err(rid, 4063, "name required")
    from hermes_cli.profiles import get_profile_dir
    try:
        profile_dir = Path(get_profile_dir(name))
    except ValueError:
        return name, None, _err(rid, 4064, f"profile '{name}' not found")
    if not profile_dir.is_dir():
        return name, None, _err(rid, 4064, f"profile '{name}' not found")
    return name, profile_dir, None


def _read_profile_yaml(profile_dir) -> dict:
    """profile.yaml as a mapping; ``{}`` when missing, unreadable, unparseable, or not a mapping."""
    def load():
        import hermes_yaml as yaml
        meta_path = profile_dir / "profile.yaml"
        return (yaml.safe_load(meta_path.read_text(encoding="utf-8-sig")) or {}) if meta_path.is_file() else {}
    loaded = _try(load, {})
    return loaded if isinstance(loaded, dict) else {}


def _clean_revisions(raw: dict) -> dict:
    """Normalise a ``_ui_meta_revisions`` map: str keys, non-bool ints clamped at 0."""
    return {str(k): max(0, int(v)) for k, v in raw.items() if isinstance(v, int) and not isinstance(v, bool)}


def _latest_message_preview(persistence, session_id):
    """≤80-char excerpt of the NEWEST active user/assistant message the owner's transcript shows,
    or "" (roster semantics)."""
    try:
        content = persistence.messages.latest_dialogue_message(session_id, owner_visible=True)
    except Exception:
        return ""
    text = " ".join(str(content or "").split()).strip()
    return text[:80] + "..." if len(text) > 80 else text


def _resurrect_recoverable_canonical(persistence, profile_path, session_id):
    """Un-archive an accidentally archived canonical row (judged read-only, written via a
    short-lived writable handle); False otherwise.

    See #92687.
    """
    try:
        row = persistence.sessions.get(session_id)
        if not row or not row.archived:
            return False
        tip_id = _try(lambda: persistence.lineage.tip(session_id), None) or session_id
        tip = (_try(lambda: persistence.sessions.get(tip_id), None) or row) if tip_id != session_id else row
        from persistence.conversation.sessions import RECOVERABLE_END_REASONS
        from persistence_assembly import open_persistence, profile_scope
        if (tip.end_reason or "") not in RECOVERABLE_END_REASONS:
            return False
        writer = open_persistence(profile_scope(home=Path(profile_path)))
        try:
            return bool(writer.sessions.unarchive_recoverable(session_id))
        finally:
            _best_effort(writer.close)
    except Exception:
        return False


def _live_count_field(db, session_id) -> dict:
    """``{"live_message_count": n}`` sized like a stored-transcript read, else ``{}`` (older stores)."""
    with _persistence_for(db) as persistence:
        return _display_count_field(persistence, session_id)


def _display_count_field(persistence, session_id) -> dict:
    """:func:`_live_count_field` on an interface handle.

    The denormalized ``message_count`` also counts folded rows (orphaned compaction marks, full
    rewinds, model-only rows), which once made the roster wait for history no reader serves."""
    from persistence.core.errors import STORE_FAILURES
    try:
        return {"live_message_count": persistence.messages.display_count(str(session_id))}
    except STORE_FAILURES:
        return {}


def _canonical_session_row(persistence, profile_path):
    """Summary of the profile's canonical "Bot Chat" row (identity is the NAME), or None.
    Follow the local receipt across resets and otherwise only compression edges;
    worker sources count as absent. ``id`` is the logical owner, ``resolved_id`` the live tip.

    The canonical chat's identity is the NAME: the session titled exactly "Bot Chat" on this profile (core
    UNIQUE(title) makes it a registry of at most one row). Complements ``last_session``: that field answers
    "what is the newest conversation", this answers "where is the forever-chat" — so a roster row's preview
    and its click target describe the same session (hermes-agent#88200) with no client-side pointer
    involved.
    """
    try:
        row = persistence.sessions.get_by_title("Bot Chat")
        session_id = str(getattr(row, "session_id", "") or "").strip()
        if not session_id or _denied_source({"source": row.source}):
            return None
        # Archived = retired (absent), except accidental reaper archives: resurrect those.
        # An archived canonical row usually means the user deliberately retired it — report absent. But the
        # ws-orphan reaper / older agent cleanup can archive it by accident (#92687): resurrect those. Judge
        # recoverability READ-ONLY first so the writable open (20s write-lock patience, the very stall this
        # refactor removes from the 5s poll) is paid only in the rare accidental-archive case, then run the
        # real predicate through unarchive_recoverable_session on a short-lived writable handle.
        if row.archived and not _resurrect_recoverable_canonical(persistence, profile_path, session_id):
            return None
        from bots.live_delivery import bot_chat_target
        head = bot_chat_target(persistence, session_id)
        row = persistence.sessions.get(head.owner) or row
        tip = head.tip
        tip_row = persistence.sessions.get(tip) or row
        started = row.started_at or 0
        return {
            "id": head.owner, "resolved_id": tip, "root_title": row.title or "",
            "title": head.display_title(row.title, row.end_reason, tip_row.title),
            "preview": _latest_message_preview(persistence, tip),
            "started_at": tip_row.started_at or started,
            "last_active": tip_row.last_activity_at or tip_row.started_at or started,
            "message_count": tip_row.message_count or 0, **_display_count_field(persistence, tip)}
    except Exception:
        return None


def _latest_profile_session_rows(persistence):
    """(newest human-facing session, newest worker session); the worker row lets rosters show a
    profile as working (workers heartbeat ``last_activity_at`` every ≤60s).

    First element mirrors session.list's deny-list (drops ``tool`` sub-agent rows and ``kanban`` dispatcher
    workers). Second element is the newest DENIED row — the freshest kanban/tool worker — so roster UIs can
    show that a profile is actively working even though worker sessions never surface in conversation lists
    (hermes-agent#90268). Workers heartbeat ``last_activity_at`` every ≤60s while running (#72016), so a
    live worker's ``last_active`` stays fresh and the client can apply its own liveness window. Best-effort:
    any failure (missing state.db, locked db, older schema) degrades to (None, None) rather than failing the
    whole profiles.list call.
    """
    from gateway.display_markers import owner_visible_prompt
    from persistence.conversation.sessions import SessionOrder, SessionQuery, SessionWindow
    try:
        human = worker = None
        for entry in persistence.sessions.list_sessions(
                SessionQuery(order=SessionOrder.LAST_ACTIVE), SessionWindow(limit=20), compact_rows=True):
            s = entry.session
            title, last_active = s.title or "", entry.last_active or s.started_at or 0
            if _denied_source({"source": s.source}):
                if worker is None:
                    worker = {"id": s.session_id, "source": (s.source or "").strip().lower(),
                              "title": title, "last_active": last_active}
            elif human is None:  # rosters want "where the conversation IS": prefer the newest text
                human = {"id": s.session_id, "title": title,
                         "preview": _latest_message_preview(persistence, s.session_id) or owner_visible_prompt(entry.preview),
                         "started_at": s.started_at or 0, "last_active": last_active,
                         "message_count": s.message_count or 0,
                         **_display_count_field(persistence, s.session_id)}
            if human is not None and worker is not None:
                break
        return human, worker
    except Exception:
        return None, None


def _profile_session_fields(row, profile_path):
    """Attach last_session / worker_session / canonical_session to a roster row. The DB is a
    read-only attach (a writable ``SessionDB()`` waits up to 20s for the write lock + runs DDL
    and stalled the 5s roster poll); no/unreadable DB -> every field None (the readers swallow)."""
    def _read() -> dict:
        from persistence_assembly import open_persistence_reader, profile_scope, store_exists
        scope = profile_scope(home=Path(profile_path))
        with contextlib.ExitStack() as handles:
            persistence = None
            if _try(lambda: store_exists(scope), False):
                persistence = _try(lambda: handles.enter_context(open_persistence_reader(scope.profile_dir)), None)
            last, worker = _latest_profile_session_rows(persistence)
            # Resolved server-side on every listing so no client carries a session pointer.
            return {"last_session": last, "worker_session": worker,
                    "canonical_session": _canonical_session_row(persistence, profile_path)}

    # These three are a pure function of the profile's session store, and the roster re-asks every
    # 5s per connection — so they are reused while that store has not moved (#117257).
    from tui_gateway.profile_roster_cache import cached_session_fields

    row.update(cached_session_fields(profile_path, _read))


def _profile_ui_meta_fields(row: dict, profile_dir) -> None:
    """Attach ``ui_meta`` / ``ui_meta_revisions`` / ``has_avatar`` from profile.yaml + assets.
    ``ui_meta_revisions`` is always present: it feature-detects gateway-owned CAS for a new profile."""
    def _read() -> dict:
        raw_meta = _read_profile_yaml(profile_dir)
        ui_meta, revisions = raw_meta.get("ui_meta"), raw_meta.get("_ui_meta_revisions")
        # Key order is wire-visible: ui_meta_revisions precedes ui_meta.
        fields = {"ui_meta_revisions":
                  _try(lambda: _clean_revisions(revisions), {}) if isinstance(revisions, dict) else {}}
        if isinstance(ui_meta, dict) and ui_meta:
            # YAML promotes unquoted timestamps to datetime/date; the handler's contract is JSON, so
            # coerce YAML-only scalars to their ISO string at the boundary (#92506).
            fields["ui_meta"] = json.loads(json.dumps(ui_meta, default=_yaml_scalar_to_json))
        if _lazy("hermes_cli.bot_onboarding", "is_onboarding_pending")(raw_meta):
            fields["onboarding_pending"] = True
        return fields

    # Second parse of this profile.yaml in the same request (``read_profile_meta`` already read it
    # for the row's description/display name) — reused while the file has not moved (#117383). The
    # ui_meta CAS writer below keeps reading it raw and uncached: it writes the document back.
    from tui_gateway.profile_roster_cache import cached_ui_meta_fields

    row.update(cached_ui_meta_fields(profile_dir, _read))
    # Cheap existence flag so rosters skip a get_asset probe per paint.
    row["has_avatar"] = _try(lambda: any((profile_dir / "assets" / f"avatar.{e}").is_file() for e in _ASSET_EXTS), False)


@_profile_handler("profiles.list", 5061)
def _(rid, params: dict) -> dict:
    """List Hermes profiles. ``include_sessions`` (default true) adds ``last_session`` /
    ``worker_session`` / ``canonical_session`` so a roster paints previews without N calls."""
    from hermes_cli.isolated_scope import scope_to_launch_profile
    from hermes_cli.primary_profile import primary_profile_name
    from hermes_cli.profiles import list_profiles
    from hermes_cli.reply_mode import read_reply_mode
    primary = primary_profile_name()
    include_sessions = is_truthy_value(params.get("include_sessions", True))
    include_routines = is_truthy_value(params.get("include_routines", False))
    out = []
    # Roster polls this every 5s: ``skill_count`` is the last known value, refreshed off-request.
    for p in scope_to_launch_profile(list_profiles(lazy_skill_count=True), lambda info: info.name):
        row = {"name": p.name, "path": str(p.path), "is_default": bool(p.is_default), "is_primary": p.name == primary, "model": p.model,
               "provider": p.provider, "description": p.description or "",
               "display_name": p.display_name or "", "reply_mode": read_reply_mode(p.path).value,
               "skill_count": p.skill_count or 0, "previous_names": list(p.previous_names or [])}
        if include_sessions:
            _profile_session_fields(row, p.path)
        _profile_ui_meta_fields(row, Path(str(p.path)))
        if include_routines:
            row["routines_enabled"] = _try(
                lambda: _lazy("tui_gateway.cron_routine_actions", "enabled_routine_count")(p.path), None)
        out.append(row)
    # bot_mode_protocol: this backend injects the Bot Mode teammate-messaging protocol into every
    # session, so clients must not append it to SOUL.md. install_id (same value as /api/status)
    # lets a multi-connection client prove WHICH machine answered a routed list.
    from hermes_cli.install_identity import get_install_id
    return _ok(rid, {"profiles": out, "bot_mode_protocol": True, "bot_birth_notice": True, "bot_about_you": True, "bot_onboarding": True, "bot_opening": True, "install_id": _try(lambda: get_install_id() or "", "")})


@method("bot_mode.about_you.get")
def _(rid, params: dict) -> dict:
    """The owner facts every Bot Mode bot shares (install-wide, not per profile)."""
    from tools.bot_mode_about_you import read_owner_view
    return _ok(rid, read_owner_view())


@method("bot_mode.about_you.set")
def _(rid, params: dict) -> dict:
    """Save owner facts (install-wide). A field left out is unchanged; ``null`` or blank clears it.
    Validates server-side (4065 on an unknown time zone) and returns the normalized facts."""
    from tools.bot_mode_about_you import read_owner_view, write_about_you
    fields = {key: params[key] for key in ("name", "timezone") if key in params}
    if "timezone_auto" in params:
        fields["timezone_auto"] = params["timezone_auto"] is True
    try:
        write_about_you(**fields)
        return _ok(rid, read_owner_view())
    except ValueError as e:
        return _err(rid, 4065, str(e))
    except OSError as e:
        return _err(rid, 5067, str(e))


@method("bot_mode.about_you.set_photo")
def _(rid, params: dict) -> dict:
    """Save or remove the owner photo (install-wide). Errors: 4068/4069/4070 as ``profiles.set_asset``, 5067 storage."""
    from tools.bot_mode_about_you import read_owner_view, write_photo
    data = params.get("data")
    if data is not None and not isinstance(data, str):
        return _err(rid, 4067, "data must be a base64 string")
    image_error = _lazy("tools.image_asset", "ImageAssetError")
    try:
        write_photo(data=data)
    except image_error as e:
        return _err(rid, _ASSET_ERROR_CODES[e.kind], str(e))
    except OSError as e:
        return _err(rid, 5067, str(e))
    return _ok(rid, read_owner_view())


@method("bot_mode.about_you.photo")
def _(rid, params: dict) -> dict:
    import base64
    from tools.bot_mode_about_you import read_photo
    photo = read_photo()
    if photo is None:
        return _ok(rid, {"data": "", "mime": "", "photo_version": ""})
    return _ok(rid, {"data": base64.b64encode(photo.data).decode("ascii"), "mime": photo.mime,
                     "photo_version": photo.version})


@method("profiles.create")
def _(rid, params: dict) -> dict:
    """Create a profile (ws twin of POST /api/profiles). Params: ``name``, ``description``,
    ``clone_from`` (omitted = fresh + bundled skills, or with ``clone_all`` a full copy of the active profile), ``display_name`` (presentation name stored in profile.yaml), ``clone_all``, ``clone_channels`` (opt-in: keep the
    source's bot tokens/allowlists — default strips them so two profiles never hold one bot), ``no_skills``, ``soul``,
    ``model`` + ``provider``, ``no_alias``, ``share_auth`` / ``mirror_credentials`` (both default true, the
    bot page's defaults: a bare ``create_profile()`` seeds a comment-only .env = NO provider headless).
    ``hermes profile create`` also sends ``clone_config`` (``--clone``: copy the caller's profile),
    ``sync_imports`` and ``report`` (add the receipt it prints, read here).

    On ``/api/ws`` it runs in the connection's profile (``ws_legacy_fallback.dispatch_legacy`` binds the
    ticket's), so ``--clone`` and the copied keys/model come from the profile the terminal is on. A
    refused create answers 4062 with ``data.type`` / ``data.message_parts`` so a client re-raises it."""
    from hermes_cli.config_backend import ConfigBackendUnavailable
    from hermes_cli.profile_provision import (
        CREATE_REFUSALS, ProfileCreateReceipt, ProfileCreateRequest, provision_profile, refusal,
    )
    name = str(params.get("name") or "").strip()
    if not name:  # the CLI shows its usual empty-name error, never "may have created"
        return _err(rid, 4061, "name required", data=refusal(ValueError("profile name cannot be empty"))[1])
    clone_from = str(params.get("clone_from") or "").strip() or None
    clone_all = is_truthy_value(params.get("clone_all", False))
    clone_config = is_truthy_value(params.get("clone_config", False)) or (bool(clone_from) and not clone_all)
    soul = params.get("soul")
    soul = soul if isinstance(soul, str) and soul.strip() else None
    model, provider = _model_provider_params(params)
    request = ProfileCreateRequest(
        name=name, clone_from=clone_from, clone_all=clone_all, clone_config=clone_config,
        no_skills=is_truthy_value(params.get("no_skills", False)),
        description=str(params.get("description") or "").strip() or None,
        clone_channels=is_truthy_value(params.get("clone_channels", False)), soul=soul,
        sync_imports=is_truthy_value(params.get("sync_imports", False)),
        alias=not is_truthy_value(params.get("no_alias", False)),
        mirror_credentials=is_truthy_value(params.get("mirror_credentials"), True),
        share_auth=is_truthy_value(params.get("share_auth"), True),
        model=model, provider=provider)
    try:
        result = provision_profile(request)
        receipt = ProfileCreateReceipt.of(request, result) if is_truthy_value(params.get("report", False)) else None
    except (Exception, ConfigBackendUnavailable) as e:  # health: allow BLE001 -- the request's one reply (a config outage is a SystemExit)
        # The full text (redacted) for Desktop's dialog; ``data`` carries it in the parts a client keeps.
        message, data = refusal(e)
        if isinstance(e, CREATE_REFUSALS):
            return _err(rid, 4062, message, data=data)
        # Not a refusal: it may have failed after the profile was made, so never "nothing was created".
        logging.getLogger(__name__).warning("profiles.create %r failed", name, exc_info=True)
        return _err(rid, 5062, message, data=data)
    path = result.path
    display_name = str(params.get("display_name") or "").strip()
    if display_name:
        from hermes_cli import profiles as profiles_mod
        _best_effort(lambda: profiles_mod.write_profile_meta(path, display_name=display_name[:64]))
    onboarding = {}
    if is_truthy_value(params.get("onboarding", False)):
        with _profile_ui_meta_lock:
            onboarding["onboarding_pending"] = _best_effort(
                lambda: _lazy("hermes_cli.bot_onboarding", "mark_onboarding_pending")(path))
    out = {"ok": True, "name": name, "path": str(path), "soul_written": soul is not None,
           "model_set": result.model_set, "mirrored": result.mirrored, "warnings": result.warnings, **onboarding}
    if receipt is not None:
        out["receipt"] = receipt.to_wire()
    return _ok(rid, out)


@_profile_handler("profiles.describe", 5063)
def _(rid, params: dict) -> dict:
    """Editor snapshot; installed skills are enabled unless in ``skills.disabled``; ``mcp_servers``
    is ``[{name, enabled, transport}]`` (best-effort)."""
    name, profile_dir, err = _resolve_profile(rid, params)
    if err is not None:
        return err
    with _hermes_home_scope(profile_dir):
        from agent.skill_utils import iter_skill_index_files
        from hermes_cli.config import load_config
        from hermes_cli.skills_config import get_disabled_skills
        cfg = load_config() or {}
        disabled = {s.lower() for s in get_disabled_skills(cfg)}
        skills_root = _lazy("hermes_constants", "get_skills_dir")(profile_dir)
        installed = [
            {"name": md.parent.name, "enabled": md.parent.name.lower() not in disabled}
            for md in (iter_skill_index_files(skills_root, "SKILL.md") if skills_root.is_dir() else ())]
        toolsets_out, pinned_set = _describe_toolsets(cfg)
        soul_path = profile_dir / "SOUL.md"
        soul = _try(lambda: soul_path.read_text(encoding="utf-8-sig", errors="replace") if soul_path.is_file() else "", "")
        mcp_cfg = _try(lambda: _lazy("hermes_cli.shared_catalog", "visible_mcp_servers")(cfg.get("mcp_servers")), None)
        mcp_out = _try(lambda m=mcp_cfg: [
            {"name": str(srv_name), "enabled": _mcp_entry_enabled(entry),
             "transport": str(entry.get("transport") or "http") if entry.get("url") else "stdio"}
            for srv_name in sorted(m.keys()) for entry in (m[srv_name],)
            if isinstance(entry, dict)
        ], []) if isinstance(mcp_cfg, dict) else []
        model_cfg = cfg.get("model") if isinstance(cfg.get("model"), dict) else {}
        meta = _try(lambda: _lazy("hermes_cli.profiles", "read_profile_meta")(profile_dir), {})
        return _ok(rid, {
            "name": name, "description": str(meta.get("description") or ""), "soul": soul,
            "model": {"provider": str(model_cfg.get("provider") or ""),
                      "default": str(model_cfg.get("default") or "")},
            "fallback_providers": _fallback_pairs(cfg.get("fallback_providers")),
            "skills": installed, "toolsets": toolsets_out,
            "toolsets_pinned": pinned_set is not None, "mcp_servers": mcp_out,
            "onboarding_pending": _try(
                lambda: _lazy("hermes_cli.bot_onboarding", "read_onboarding_pending")(profile_dir), False)})


def _write_soul_locked(profile_dir, soul: str) -> None:
    with _hermes_home_scope(profile_dir):
        _lazy("tools.memory_tool_identity", "replace_soul")(profile_dir, soul)


@_profile_handler("profiles.configure", 5064)
def _(rid, params: dict) -> dict:
    """Editor Save: ``name`` plus any of ``ui_meta`` (+ ``ui_meta_expected_revisions``), ``soul``,
    ``description``, ``reply_mode`` (``short`` / ``normal`` / ``detailed``), ``model`` + ``provider`` (+ ``confirm_expensive_model``), ``disabled_skills``,
    ``enabled_mcp_servers`` (a legacy ``enabled_toolsets`` is accepted and ignored); sections are independent, ``applied`` reports each."""
    _name, profile_dir, err = _resolve_profile(rid, params)
    if err is not None:
        return err
    if _lazy("hermes_cli.config_backend", "user_config_ignored")():  # before SOUL.md or profile.yaml
        return _err(rid, 5064, str(_lazy("hermes_cli.config_backend", "ConfigIgnoredError")()))
    applied = {}
    if isinstance(params.get("ui_meta"), dict):
        _configure_ui_meta(profile_dir, params, applied)
    if isinstance(params.get("soul"), str):
        applied["soul"] = _best_effort(lambda: _write_soul_locked(profile_dir, params["soul"]))
    if isinstance(params.get("description"), str):
        write_meta = _lazy("hermes_cli.profiles", "write_profile_meta")
        applied["description"] = _best_effort(lambda: write_meta(
            profile_dir, description=params["description"].strip(), description_auto=False))
    if isinstance(params.get("reply_mode"), str):
        reply_mode = _lazy("hermes_cli.reply_mode", "ReplyMode")
        write_reply_mode = _lazy("hermes_cli.reply_mode", "write_reply_mode")
        applied["reply_mode"] = _best_effort(lambda: write_reply_mode(profile_dir, reply_mode(params["reply_mode"])))
    if applied.get("ui_meta"):
        _lazy("gateway.chat_identity_sync", "schedule_identity_sync")(_name, profile_dir)
    confirm_message = _configure_model(profile_dir, params, applied)
    if isinstance(params.get("fallback_providers"), list):
        _configure_fallbacks(profile_dir, params["fallback_providers"], applied)
    if any(isinstance(params.get(k), list) for k in ("disabled_skills", "enabled_mcp_servers")):
        _configure_cfg_sections(profile_dir, params, applied)
    # confirm_* is the shape config.set returns, so clients reuse one confirm handler.
    return _ok(rid, {"ok": all(applied.values()) if applied else True, "applied": applied,
                     **({"confirm_required": True, "confirm_message": confirm_message}
                        if confirm_message is not None else {})})


@_profile_handler("profiles.onboard", 5068)
def _(rid, params: dict) -> dict:
    _name, profile_dir, err = _resolve_profile(rid, params)
    if err is not None:
        return err
    purpose = params.get("purpose")
    answered = isinstance(purpose, str) and bool(purpose.strip())
    dismiss = is_truthy_value(params.get("dismiss", False))
    if answered == dismiss:
        return _err(rid, 4077, "Send either a purpose or dismiss, not both or neither.")
    summary = None
    with _hermes_home_scope(profile_dir):
        if answered:
            identity_error = _lazy("tools.memory_tool_identity", "IdentityError")
            apply_purpose = _lazy("tools.memory_tool_identity", "apply_onboarding_purpose")
            try:
                summary = apply_purpose(profile_dir, purpose).get("summary")
            except identity_error as e:
                return _err(rid, 4077, str(e))
            except OSError:
                return _err(rid, 5068, "Could not save this right now; nothing was changed.")
        with _profile_ui_meta_lock:
            cleared = _lazy("hermes_cli.bot_onboarding", "clear_onboarding_pending")(profile_dir)
    return _ok(rid, {"ok": True, "cleared": cleared, "summary": summary})


@_profile_handler("profiles.identity.undo", 5069)
def _(rid, params: dict) -> dict:
    _name, profile_dir, err = _resolve_profile(rid, params)
    if err is not None:
        return err
    change_id = str(params.get("change_id") or "").strip()
    if not change_id:
        return _err(rid, 4077, "change_id required")
    identity_error = _lazy("tools.memory_tool_identity", "IdentityError")
    with _hermes_home_scope(profile_dir):
        try:
            result = _lazy("tools.memory_tool_identity", "undo_identity")(profile_dir, change_id)
        except identity_error as e:
            return _err(rid, 4078, str(e))
        except OSError:
            return _err(rid, 5069, "Could not restore the earlier version right now; nothing was changed.")
    return _ok(rid, {"ok": True, "summary": str(result.get("summary") or "")})


@_profile_handler("profiles.set_asset", 5065)
def _(rid, params: dict) -> dict:
    """Store ``assets/<asset>.<ext>`` atomically. Params: ``name``, ``asset`` (``"avatar"`` only),
    ``data`` (data URL or base64; PNG/JPEG/WebP ≤2MB, format sniffed) or ``clear: true``."""
    asset = str(params.get("asset") or "avatar").strip().lower()
    if not str(params.get("name") or "").strip():
        return _err(rid, 4063, "name required")
    if asset != "avatar":
        return _err(rid, 4066, f"unknown asset '{asset}' (supported: avatar)")
    _name, profile_dir, err = _resolve_profile(rid, params)
    if err is not None:
        return err
    assets_dir = profile_dir / "assets"
    if is_truthy_value(params.get("clear", False)):
        removed = _unlink_asset_files(assets_dir, asset)
        _lazy("gateway.chat_identity_sync", "schedule_identity_sync")(_name, profile_dir)
        return _ok(rid, {"ok": True, "asset": asset, "size": 0, "removed": removed})
    data = str(params.get("data") or "")
    if not data:
        return _err(rid, 4067, "data required (data URL or base64)")
    image_error = _lazy("tools.image_asset", "ImageAssetError")
    try:
        blob, ext = _lazy("tools.image_asset", "decode_image")(data)
    except image_error as e:
        return _err(rid, _ASSET_ERROR_CODES[e.kind], str(e))
    assets_dir.mkdir(parents=True, exist_ok=True)
    _unlink_asset_files(assets_dir, asset)  # one canonical file per asset
    tmp = assets_dir / f"{asset}.{ext}.tmp"
    tmp.write_bytes(blob)
    tmp.replace(assets_dir / f"{asset}.{ext}")
    _lazy("gateway.chat_identity_sync", "schedule_identity_sync")(_name, profile_dir)
    return _ok(rid, {"ok": True, "asset": asset, "size": len(blob)})


@_profile_handler("profiles.get_asset", 5066)
def _(rid, params: dict) -> dict:
    """Profile asset as a data URL; absent is ``found: false``, not an error."""
    asset = str(params.get("asset") or "avatar").strip().lower()
    import base64
    _name, profile_dir, err = _resolve_profile(rid, params)
    if err is not None:
        return err
    for ext, mime in _ASSET_EXTS.items():
        target = profile_dir / "assets" / f"{asset}.{ext}"
        if target.is_file():
            blob = target.read_bytes()
            return _ok(rid, {"found": True, "mime": mime, "size": len(blob),
                             "data": f"data:{mime};base64,{base64.b64encode(blob).decode('ascii')}"})
    return _ok(rid, {"found": False})


def _describe_toolsets(cfg):
    """``(toolsets, pinned_set)`` as the `hermes tools` checklist presents them (the raw registry
    leaks platform composites and reports everything enabled without a pin)."""
    from hermes_cli.tools_config import _get_effective_configurable_toolsets, _toolset_allowed_for_platform
    from tools.toolsets import _coerce_platform_toolsets_value, _get_platform_tools
    from tools.toolsets import resolve_toolset
    pinned = _coerce_platform_toolsets_value((cfg.get("platform_toolsets") or {}).get("cli"), "cli")
    pinned_set = _clean_names(pinned) if isinstance(pinned, list) else None
    platform_enabled = _try(lambda: set(_get_platform_tools(cfg, "cli", include_default_mcp_servers=False)), set())
    default_off = _try(lambda: _lazy("hermes_cli.tools_config", "_DEFAULT_OFF_TOOLSETS"), set())
    toolsets_out = []
    for ts_name, ts_label, ts_desc in _get_effective_configurable_toolsets():
        enabled = ts_name in (pinned_set if pinned_set is not None else platform_enabled)
        # Default-off integrations are noise unless already enabled.
        if not _toolset_allowed_for_platform(ts_name, "cli") or (ts_name in default_off and not enabled):
            continue
        toolsets_out.append({"name": ts_name, "label": ts_label, "description": ts_desc or "",
                             "tool_count": _try(lambda: len(set(resolve_toolset(ts_name))), 0),
                             "enabled": enabled})
    return toolsets_out, pinned_set


def _bots_title(ui_meta: dict):
    bots = ui_meta.get("hermes-bots")
    return bots.get("title") if isinstance(bots, dict) else None


def _configure_ui_meta(profile_dir, params, applied) -> None:
    """Merge ``params["ui_meta"]`` key-wise into profile.yaml (None deletes). 64KB cap (rides
    every roster paint). ``ui_meta_expected_revisions``: per-key CAS, any mismatch rejects the
    whole write; revisions survive deletion so a stale client cannot recreate a removed key."""
    applied["ui_meta"] = False
    try:
        incoming = params["ui_meta"]
        if len(json.dumps(incoming)) > 65536:
            return
        expected = params.get("ui_meta_expected_revisions")
        if expected is not None and not isinstance(expected, dict):
            raise ValueError("ui_meta_expected_revisions must be an object")
        with _profile_ui_meta_lock, _lazy("hermes_cli.profile_yaml", "profile_yaml_lock")(profile_dir):
            existing = _read_profile_yaml(profile_dir)
            raw_revisions = existing.get("_ui_meta_revisions")
            revisions = _clean_revisions(raw_revisions if isinstance(raw_revisions, dict) else {})
            conflicts = {}
            for key in incoming if isinstance(expected, dict) else ():
                wanted, actual = expected.get(key), revisions.get(key, 0)
                if not isinstance(wanted, int) or isinstance(wanted, bool) or wanted < 0 or wanted != actual:
                    conflicts[key] = {"expected": wanted, "actual": actual}
            if conflicts:
                applied["ui_meta_conflicts"] = conflicts
                applied["ui_meta_revisions"] = {key: revisions.get(key, 0) for key in incoming}
                return
            current = existing.get("ui_meta")
            current = current if isinstance(current, dict) else {}
            old_title = _bots_title(current)
            for key, value in incoming.items():
                if value is None:
                    current.pop(key, None)
                else:
                    current[key] = value
                revisions[key] = revisions.get(key, 0) + 1
            if current:
                existing["ui_meta"] = current
            else:
                existing.pop("ui_meta", None)
            existing["_ui_meta_revisions"] = revisions
            from utils import atomic_yaml_write
            atomic_yaml_write(profile_dir / "profile.yaml", existing, sort_keys=False)
            applied["ui_meta"] = True
            applied["ui_meta_revisions"] = {key: revisions[key] for key in incoming}
            if _bots_title(current) != old_title:
                # A client writing another machine's bot title lands here; the Desktop's
                # `[bot-meta win=…]` desktop.log line at the same time names the window.
                logging.getLogger(__name__).info(
                    "ui_meta hermes-bots title for profile %s: %r -> %r (revision %s)",
                    params.get("name") or profile_dir.name, old_title, _bots_title(current),
                    revisions.get("hermes-bots"))
    except Exception:
        applied["ui_meta"] = False


def _profile_group_selection_context(profile_dir, target_model):
    """The largest measured context among this profile's affected group members. The store is read through a
    reader's handle, which ``persisted_anchor_tokens`` does not read through, so the anchor read here is applied
    the way that helper applies it."""
    from agent.compaction.context_accounting import _serialize, anchored_context_tokens
    from persistence.workers.vocabulary import USAGE_ANCHOR_MODEL_CONFIG_KEY
    from hermes_cli.model_selection_guards import SelectionContext
    from persistence.conversation.sessions import SessionQuery, SessionWindow
    from persistence_assembly import open_persistence_reader, profile_scope, store_exists

    scope = profile_scope(home=Path(profile_dir))
    if not store_exists(scope):
        return None

    largest = None
    with open_persistence_reader(scope.profile_dir) as store:
        sessions = store.sessions.list_sessions(
            SessionQuery(sources=("bot_room",), include_hidden=True), SessionWindow(limit=None), compact_rows=True)
        for entry in sessions:
            current_model = entry.session.model
            if current_model == target_model:
                continue
            sid = entry.session.session_id
            anchor = store.sessions.get_model_config_value(sid, USAGE_ANCHOR_MODEL_CONFIG_KEY)
            if not anchor:
                continue
            history = [m.as_openai_message() for m in store.messages.read_conversation(sid)]
            tokens = anchored_context_tokens(history, _serialize(anchor))
            if tokens and (largest is None or tokens > (largest.context_tokens or 0)):
                largest = SelectionContext(context_tokens=tokens, current_model=current_model)
    return largest


def _configure_model(profile_dir, params, applied):
    """Apply a ``model`` + ``provider`` pin, or return a confirm message and write NOTHING (client
    resends with ``confirm_expensive_model``). A failing guard = no warning (as _apply_model_switch)."""
    model, provider = _model_provider_params(params)
    if not (model and provider):
        return None
    confirm_message = None
    # #95293 remainder: this is the Bots editor's model-switch path, and it used to write guarded
    # (data-policy / expensive) models silently — the ONE surface that bypassed the selection guard every
    # other switch path enforces. Same handshake contract as ``config.set model``: without
    # ``confirm_expensive_model`` a guarded pick answers ``confirm_required`` + ``confirm_message`` and
    # writes NOTHING; the client resends with ``confirm_expensive_model: true`` once the user confirms. A
    # misbehaving guard must never break the save (treated as "no warning"), matching
    # ``_apply_model_switch``.
    if not is_truthy_value(params.get("confirm_expensive_model", False)):
        warn = _lazy("hermes_cli.model_selection_guards", "combined_selection_warning")
        context = _try(lambda: _profile_group_selection_context(profile_dir, model), None)
        with _hermes_home_scope(profile_dir):
            confirm_message = _try(
                lambda: getattr(warn(model, provider=provider, selection_context=context), "message", None), None)
    if confirm_message is None:
        applied["model"] = _best_effort(lambda: _pin_profile_model(profile_dir, provider, model))
    return confirm_message


def _fallback_pairs(value) -> list:
    return [{"provider": str(e.get("provider") or ""), "model": str(e.get("model") or "")}
            for e in value if isinstance(e, dict) and e.get("provider") and e.get("model")] \
        if isinstance(value, list) else []


def _configure_fallbacks(profile_dir, wanted, applied) -> None:
    """Replace ``fallback_providers`` with the complete ``{provider, model}`` pairs sent, in order. An
    entry already configured for the same pair keeps its hand-written routing (``base_url``,
    ``key_env``, ...) so a reorder never reroutes it to the public provider (#89184)."""
    with _hermes_home_scope(profile_dir):
        from hermes_cli.config import load_config, save_config
        cfg = load_config() or {}
        existing = cfg.get("fallback_providers")
        known = {(str(e.get("provider")), str(e.get("model"))): e for e in existing or [] if isinstance(e, dict)}
        chain = []
        for pair in _fallback_pairs(wanted):
            chain.append({**known.get((pair["provider"], pair["model"]), {}), **pair})
        cfg["fallback_providers"] = chain
        applied["fallback_providers"] = _best_effort(lambda: save_config(cfg)) \
            and _landed(cfg, ("fallback_providers",))


def _clean_names(values) -> set:
    return {str(v).strip() for v in values if str(v).strip()}


def _mcp_entry_enabled(entry: dict) -> bool:
    """The runtime's ``enabled`` reader; a legacy ``disabled: true`` (what older editors wrote,
    migrated by config v46) still reads as off."""
    from tools.mcp.models import mcp_server_enabled
    return mcp_server_enabled(entry)


def _save_mcp_toggles(cfg, enabled, launch_mcp, save_config) -> None:
    """Write the ``enabled`` flag every runtime resolver reads (``enabled_mcp_server_names``,
    coding_context, oneshot); the legacy ``disabled`` key is dropped so old configs migrate."""
    shared = _lazy("hermes_cli.shared_catalog", "shared_mcp_names")()
    from tools.mcp.models import write_mcp_server_enabled
    owned = set()
    if not _lazy("hermes_cli.shared_catalog", "home_is_root")():
        owned = set(_lazy("hermes_cli.shared_catalog", "root_entries")())
    wanted = _clean_names(enabled)
    mcp_cfg = cfg.get("mcp_servers") if isinstance(cfg.get("mcp_servers"), dict) else {}
    for srv in wanted - owned:
        if isinstance(mcp_cfg.get(srv), dict):
            continue
        if srv in shared:
            mcp_cfg[srv] = {}
        elif isinstance(launch_mcp.get(srv), dict):
            mcp_cfg[srv] = dict(launch_mcp[srv])
    mcp_cfg = _lazy("hermes_cli.shared_catalog", "prune_stale_bot_entries")(mcp_cfg)
    for srv, entry in mcp_cfg.items():
        if isinstance(entry, dict) and srv not in owned:
            write_mcp_server_enabled(entry, srv in wanted)
    if mcp_cfg:
        cfg["mcp_servers"] = mcp_cfg
    save_config(cfg)


def _configure_cfg_sections(profile_dir, params, applied) -> None:
    """Apply ``disabled_skills`` / ``enabled_mcp_servers`` (replace semantics). An undefined MCP server is copied from the LAUNCH
    catalog (unknown names skipped); credentials stay in .env/auth."""
    want_mcp = isinstance(params.get("enabled_mcp_servers"), list)
    launch_mcp = {}
    if want_mcp:  # launch catalog read BEFORE the home override flips config resolution
        # RAW: a copied entry keeps its ${VAR} refs instead of the launch profile's expanded secrets.
        load_launch = _lazy("hermes_cli.config", "read_user_config_raw")
        launch_mcp = _try(lambda: (load_launch() or {}).get("mcp_servers"), {})
        launch_mcp = launch_mcp if isinstance(launch_mcp, dict) else {}
    with _hermes_home_scope(profile_dir):
        from hermes_cli.config import load_config, save_config
        cfg = load_config() or {}
        if isinstance(params.get("disabled_skills"), list):
            try:
                from hermes_cli.skills_config import save_disabled_skills
                save_disabled_skills(cfg, _clean_names(params["disabled_skills"]))
                applied["skills"] = _landed(cfg, ("skills", "disabled"))
                cfg = load_config() or {}
            except Exception:
                applied["skills"] = False
        if want_mcp:
            mcp_cfg = load_config() or {}
            applied["mcp_servers"] = _best_effort(lambda: _save_mcp_toggles(
                mcp_cfg, params["enabled_mcp_servers"], launch_mcp, save_config)) \
                and _landed(mcp_cfg, ("mcp_servers",), _mcp_toggle_state)


def _mcp_toggle_state(servers):
    """Every toggle field ``_save_mcp_toggles`` writes, per server: ``enabled`` AND the legacy
    ``disabled`` it removes. A lock that kept ``disabled: true`` leaves the server off for the
    editor (and on for the runtime) although ``enabled`` landed, so it must not read as applied."""
    if not isinstance(servers, dict):
        return servers
    return {k: (e.get("enabled"), e.get("disabled", _ABSENT)) for k, e in servers.items() if isinstance(e, dict)}


_ABSENT = "<absent>"


def _landed(cfg: dict, path: tuple, key=lambda v: v) -> bool:
    """Whether the section a bulk ``save_config`` was asked to write now reads back as written.
    Under Remote Config a bulk save omits a locked key (with a stderr note) instead of raising, so
    an editor that reported success after the save would acknowledge an edit the plane refused.
    Compared on the user layer as read back (the effective doc in remote mode), absent == absent."""
    from hermes_cli.config import read_user_config_raw

    def at(doc):
        node = doc
        for seg in path:
            if not isinstance(node, dict) or seg not in node:
                return None
            node = node[seg]
        return node

    return key(at(read_user_config_raw() or {})) == key(at(cfg))


def _unlink_asset_files(assets_dir, asset) -> int:
    """Delete every ``<asset>.<ext>`` in ``assets_dir``; returns how many existed."""
    present = [t for t in (assets_dir / f"{asset}.{ext}" for ext in _ASSET_EXTS) if t.is_file()]
    return len([t.unlink() for t in present])


def register(server) -> None:
    bind_module(globals(), server)
