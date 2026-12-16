"""Write-side safety guards for write_file / patch.

Every guard returns ``None`` when the write may proceed, else an error string
the tool returns verbatim.
Guards, in the order the tools apply them: ``_check_sensitive_path`` (hard
deny), ``_check_binary_document_write``, ``check_unattended_write`` (cron, ``-q`` and unattended
platforms only), ``_check_cross_profile_path`` (sandbox-mirror lost-work), ``_is_internal_file_tool_content``.
``_stale_overwrite_blocker`` (write_file only, under the per-path lock) refuses a
whole-file overwrite of content this task never saw or that changed since.
"""

import fnmatch
import os
import unicodedata
from pathlib import Path

from agent.file_safety import (
    UNATTENDED_WRITE_CLASSES, deny_key, get_nt_namespace_error, get_write_denied_error,
    is_pseudo_filesystem_write_path, unattended_write_class)
from hermes_constants import get_hermes_home, named_profile_home
from tools.builtin.files import state as file_state
from tools.builtin.files.binary import (
    has_binary_extension,
    has_opaque_document_extension,
    is_pdf_path,
    is_sqlite_sidecar,
)
from terminal_backends.workspace_paths import (
    _expand_tilde, _resolve_path_for_task, _ssh_path_escapes_home, _terminal_env_type_for_task)
from tools.builtin.files.tracking import _file_version
import itertools

# Prefixes matched after realpath. macOS: /private/var mirrors /var — block the
# sensitive subtrees only; a blanket "/private/var/" refuses every temp-file
# write because $TMPDIR, /tmp and /var/folders all realpath there.
_SENSITIVE_PATH_PREFIXES = (
    "/etc/", "/boot/", "/usr/lib/systemd/",
    "/private/etc/",
    "/private/var/db/", "/private/var/root/")
_SENSITIVE_EXACT_PATHS = {"/var/run/docker.sock", "/run/docker.sock"}

def _get_hermes_config_resolved() -> str | None:
    """Resolved absolute path of the Hermes config file for the ACTIVE profile.

    Resolved per call, never memoised: a multiplexed gateway serves many profiles
    in one process, and a memo would let a later profile rewrite its own
    ``config.yaml`` (#107327). ``None`` when the home cannot be resolved: no
    unrelated home is ever substituted."""
    try:
        return str((get_hermes_home() / "config.yaml").resolve())
    except Exception:
        return None


def _get_real_hermes_home() -> str | None:
    """Realpath of the Hermes home for the ACTIVE profile, resolved per call so it tracks the per-turn
    ``HERMES_HOME`` scope (#107327). ``None`` when it cannot be resolved: the ``~/.hermes`` exemption is
    skipped and the rule runs."""
    try:
        return os.path.realpath(str(get_hermes_home()))
    except Exception:
        return None


def _hermes_exempt_homes() -> tuple[str, ...]:
    """Realpaths of the Hermes home tree(s) the project-local ``.hermes`` rule stays out of: the ACTIVE
    profile's home, plus the Hermes ROOT when that home is a named profile (``<root>/profiles/<name>``), so
    the agent's own store (LEDGER.md / MEMORY.md / USER.md ...) is never mistaken for a project's
    ``.hermes/config.yaml`` (#110630). Instruction files and ``extra_patterns`` still match inside these
    homes (#92146)."""
    home = _get_real_hermes_home()
    if not home:
        return ()
    try:
        profile_home = named_profile_home(home)
    except Exception:
        profile_home = None
    if profile_home is None:
        return (home,)
    root = os.path.realpath(str(Path(str(profile_home)).parent.parent))
    return (home, root) if root and root != home else (home,)


def _resolved_or_raw(filepath: str, task_id: str) -> str:
    """Task-resolved path string, falling back to the raw input on resolution failure."""
    try:
        return str(_resolve_path_for_task(filepath, task_id))
    except (OSError, ValueError):
        return filepath


def _writes_host_filesystem(task_id: str) -> bool:
    """Whether this task's writes land on THIS host's disk: only then may a guard stat the target.
    A hosted path names the tenant's sandbox and an SSH/container path the backend's filesystem;
    probing the same string here would judge an unrelated host file."""
    from terminal_backends.hosted_scope import hosted_scope
    return hosted_scope() is None and _terminal_env_type_for_task(task_id) == "local"


def _same_existing_file(path: str, other: str) -> bool:
    """Whether *path* names the existing file *other*: on a case-insensitive filesystem
    ``Config.YAML`` is ``config.yaml`` even though the strings differ."""
    try:
        return os.path.samefile(path, other)
    except (OSError, ValueError):
        return False


def _check_sensitive_path(filepath: str, task_id: str = "default") -> str | None:
    """Return an error message if the path targets a sensitive system location."""
    # NT/device-namespace guard on the RAW string, BEFORE the task-base join:
    # on POSIX a leading "\??\" reads as a relative segment and gets anchored
    # under the base dir, hiding the prefix from the resolved-path checks,
    # while the same string relayed to a Windows host (remote backend, desktop
    # bridge) triggers the NTLM-leak vector. See agent/file_safety.py.
    nt_err = get_nt_namespace_error(filepath, verb="Write")
    if nt_err:
        return nt_err
    try:
        expanded = _expand_tilde(filepath, task_id)
    except ValueError as exc:  # a hosted ``~`` the sandbox gives no meaning to
        return f"Refusing to write to {filepath}: {exc}"
    candidates = (_resolved_or_raw(filepath, task_id), os.path.normpath(expanded))
    if _ssh_path_escapes_home(candidates[0]) and _terminal_env_type_for_task(task_id) == "ssh":
        return (
            f"Refusing to write to {filepath}: it climbs above the SSH home and the remote "
            "home could not be detected, so its target cannot be checked. Pass an absolute path.")
    if any(is_pseudo_filesystem_write_path(c) for c in candidates):
        return (f"Refusing to write to device or kernel pseudo-filesystem path: {filepath}\n"
                "Use the terminal tool if you need to write to a device or kernel file.")
    keys = [deny_key(c) for c in candidates]
    if any(k.startswith(_SENSITIVE_PATH_PREFIXES) or k in _SENSITIVE_EXACT_PATHS for k in keys):
        return (
            f"Refusing to write to sensitive system path: {filepath}\n"
            "Use the terminal tool with sudo if you need to modify system files.")
    # approvals.deny rules live in config.yaml; a prompt-injected agent could silently remove them by editing it.
    hermes_config = _get_hermes_config_resolved()
    if hermes_config and (deny_key(hermes_config) in keys or (
            _writes_host_filesystem(task_id) and _same_existing_file(candidates[0], hermes_config))):
        return (
            f"Refusing to write to Hermes config file: {filepath}\n"
            "Agent cannot modify security-sensitive configuration with file tools. "
            # The CLI is the sanctioned route (a change to the approval policy through it asks
            # first), not editing this same file, and the profile's path differs per platform
            # (%LOCALAPPDATA%\hermes on Windows), so none is named here (#150443).
            "Change a setting with 'hermes config set <key> <value>' and read it back with "
            "'hermes config get <key>'; 'hermes config path' prints where the file is.")
    # A hosted path names the tenant's sandbox, and its skills are not this host's: resolving it
    # against this profile's locked skills would stat host paths and name host skills.
    from tools.context import host_feature_enabled
    if not host_feature_enabled("skills"):
        return None
    from tools.skill_lock import path_refusal
    if reason := path_refusal(candidates):
        return f"Refusing to write to {filepath}: {reason}"
    return None


# Files that steer FUTURE agent behavior are a prompt-injection persistence vector (AGENTS.md / CLAUDE.md /
# SOUL.md / .cursorrules / project .hermes tree). Basenames match in ANY directory, case-insensitively, because
# project-context instruction files are loaded from cwd trees. Ported from RooCodeInc/Roo-Code
# RooProtectedController (Apache-2.0); symlink lesson from #41351: always realpath before matching.
_PROTECTED_INSTRUCTION_BASENAMES = frozenset({
    "agents.md", "claude.md", "soul.md", ".cursorrules"})


def _name_key(name: str) -> str:
    """``name`` as APFS compares it: NFC, then full Unicode case folding. ``.lower()`` keeps ``ſ`` and
    ``ß``, which APFS folds to ``s``/``ss``, so ``AGENTſ.md`` opens ``AGENTS.md`` (CERT/CC VU#604762)."""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", name).casefold())


def _protected_instruction_config() -> tuple[bool, list[str]]:
    """Return ``(enabled, extra_patterns)`` from ``security.protected_instruction_files`` /
    ``security.protected_instruction_extra_patterns`` (fnmatch on basename). Config read
    failures keep the rule ON: fail-safe for a security boundary."""
    try:
        from hermes_cli.config import load_config, cfg_get
        cfg = load_config()
        enabled = cfg_get(cfg, "security", "protected_instruction_files", default=True)
        extra = cfg_get(cfg, "security", "protected_instruction_extra_patterns", default=[])
    except Exception:
        return True, []
    if not isinstance(enabled, bool):
        enabled = True
    if not isinstance(extra, list):
        extra = []
    return enabled, [str(p) for p in extra if p]


def _protected_instruction_reason(filepath: str, task_id: str = "default",
                                  *, enabled: bool | None = None,
                                  extra_patterns: list[str] | None = None) -> str | None:
    """Return a short label when ``filepath`` targets a protected instruction file, else ``None``.

    Matching runs on BOTH the normalized input path and its realpath so neither a symlink pointing AT a
    protected file (#41351) nor a protected name that is itself a symlink escapes the rule. ``..`` traversal
    is neutralized by normpath/realpath before the basename compare.
    """
    if enabled is None or extra_patterns is None:
        enabled, extra_patterns = _protected_instruction_config()
    if not enabled:
        return None

    from terminal_backends.hosted_scope import hosted_scope, sandbox_lexical_path
    hosted = hosted_scope() is not None
    try:
        normalized = os.path.normpath(_expand_tilde(filepath, task_id))
    except ValueError:
        if not hosted:
            raise
        normalized = os.path.normpath(filepath)  # a hosted ``~`` with no sandbox meaning: judged as written
    try:
        anchored = str(_resolve_path_for_task(filepath, task_id))
        lexical = sandbox_lexical_path(anchored)  # a hosted agent's sandbox path: never resolved here
        resolved = lexical if lexical is not None else os.path.realpath(anchored)
    except (OSError, ValueError, RuntimeError):
        resolved = normalized if hosted else os.path.realpath(normalized)

    for candidate in (normalized, resolved):
        base = os.path.basename(candidate)
        # Folded keys only ADD matches: the lowercase pair stays, since a glob's ``?`` or ``[ß]`` matches the
        # one-char ``ß`` but not its folded ``ss``.
        keys = (base.lower(), _name_key(base))
        if keys[1] in _PROTECTED_INSTRUCTION_BASENAMES or any(
                fnmatch.fnmatch(key, norm(pattern)) for pattern in extra_patterns
                for key, norm in zip(keys, (str.lower, _name_key))):
            return base

    for real_home in _hermes_exempt_homes():
        if resolved == real_home or resolved.startswith(real_home + os.sep):
            return None

    for candidate in (normalized, resolved):
        # Only the IMMEDIATE parent counts: matching any ancestor would flag every write inside a
        # checkout living under ~/.hermes.
        parts = candidate.replace("\\", "/").rstrip("/").split("/")
        if len(parts) >= 2 and deny_key(parts[-2]) == ".hermes":
            return candidate
    return None


def _unattended_write_targets(paths: list[str], task_id: str) -> list[str]:
    """``label: path`` for every path that steers future behavior: agent-instruction files, ``~/.ssh/config``
    and shell startup files."""
    enabled, extra = _protected_instruction_config()
    targets: list[str] = []
    for p in paths:
        if reason := _protected_instruction_reason(p, task_id, enabled=enabled, extra_patterns=extra):
            targets.append(f"agent-instruction file(s) ({reason})")
        elif write_class := unattended_write_class(_resolved_or_raw(p, task_id)):
            targets.append(f"{UNATTENDED_WRITE_CLASSES[write_class]} ({p})")
    return targets


def check_write_denied(paths: list[str], task_id: str = "default") -> str | None:
    """Refuse a write to a path the safe root or the protected-path rules deny, before any read-first
    or review step asks the model for work it can never finish. Another backend's writer decides its own
    spelling, so only host-side writes are judged here."""
    if not _writes_host_filesystem(task_id):
        return None
    for path in paths:
        if denied := get_write_denied_error(_resolved_or_raw(path, task_id)):
            return denied
    return None


def check_unattended_write(paths: list[str], task_id: str = "default") -> str | None:
    """Refuse a write/patch to a file that steers future behavior when nobody is present to review it
    (cron, ``-q``, unattended platform), per ``approvals.cron_mode`` / ``single_query_mode`` /
    ``unattended_mode``. Interactive and gateway turns write without asking. ONE such file refuses the
    ENTIRE multi-file patch."""
    from approval.context import _no_user_can_answer
    if not _no_user_can_answer():
        return None
    from approval.gate import unattended_write_refusal
    targets = _unattended_write_targets(paths, task_id)
    return unattended_write_refusal(", ".join(dict.fromkeys(targets))) if targets else None


def _get_container_mirror_prefix_for_task(task_id: str = "default") -> str | None:
    """Return the container-side Hermes mirror prefix for persistent Docker file tools."""
    try:
        from tools.terminal_tool import (
            _cached_env_on_backend, _env_lock, _get_env_config, _planned_backends,
            _resolve_container_task_id)
        container_key = _resolve_container_task_id(task_id)
        backends = _planned_backends(task_id)
        with _env_lock:
            env = (_cached_env_on_backend(container_key, backends)
                   or _cached_env_on_backend(task_id, backends))
        if env is not None:
            persistent_docker = (env.__class__.__name__ == "DockerEnvironment"
                                 and bool(getattr(env, "_persistent", False)))
            return "/root/.hermes" if persistent_docker else None
        config = _get_env_config()
    except Exception:
        return None
    if config.get("env_type") == "docker" and config.get("container_persistent", True):
        return "/root/.hermes"
    return None


def _check_cross_profile_path(filepath: str, task_id: str = "default") -> str | None:
    """Soft-guard: warn when ``filepath`` lands on a host-side or Docker sandbox MIRROR of
    Hermes state (a write the host never reads). Not profile isolation — that guard was
    removed; ``cross_profile=True`` keeps bypassing this one for replay compat. Fails open."""
    try:
        from agent.file_safety import get_container_mirror_warning, get_sandbox_mirror_warning
    except Exception:
        return None
    resolved = _resolved_or_raw(filepath, task_id)
    warning = get_sandbox_mirror_warning(resolved)
    if warning is not None:
        return warning
    return get_container_mirror_warning(resolved, mirror_prefix=_get_container_mirror_prefix_for_task(task_id))


def _target_regular_file_state(filepath: str, task_id: str = "default") -> str:
    """Is a REGULAR file at *filepath* present where the write will execute
    (the task's backend, not the controller's disk — #122662)?

    Returns ``"exists"``, ``"absent"`` or ``"unavailable"``. Host-backed envs
    keep ``Path.is_file`` semantics; anything not proven absent is
    ``"unavailable"`` and callers must fail closed.
    """
    from tools.builtin.files.tool import _file_ops_uses_host_paths, _get_file_ops
    try:
        resolved = str(_resolve_path_for_task(filepath, task_id))
    except Exception:
        resolved = None
    try:
        file_ops = _get_file_ops(task_id)
    except Exception:
        return "unavailable"
    if _file_ops_uses_host_paths(file_ops):
        # Host writes land on the resolved path, else today's HOST
        # ``_expand_tilde`` fallback — probe exactly that string.
        probe = _expand_tilde(filepath, task_id) if resolved is None else resolved
        try:
            return "exists" if Path(probe).is_file() else "absent"
        except OSError:
            return "absent"
    try:
        # Backend writes land on ``_expand_path(_resolved or path)``: the
        # backend's own home for a tilde fallback, never the host's.
        _size, status = file_ops._probe_regular_file(file_ops._expand_path(resolved or filepath))
    except Exception:
        return "unavailable"
    if status in ("ok", "bad_size"):
        # bad_size: ``[ -f ]`` succeeded, only ``wc`` was unparseable.
        return "exists"
    if status in ("missing", "not_regular"):
        # not_regular: no REGULAR file at the path (dir/FIFO/dangling link) —
        # the same answer Path.is_file gives on the host.
        return "absent"
    return "unavailable"


def _check_binary_document_write(filepath: str, task_id: str = "default") -> str | None:
    """Reject text-tool writes that would corrupt a binary document (read_file showed
    EXTRACTED text, so the model may write it back). Opaque document formats and
    SQLite sidecars (-wal/-shm/-journal) are always rejected; .pdf and every other
    BINARY_EXTENSIONS suffix only when OVERWRITING an existing file (raw PDF syntax
    is text-authorable and text fixtures named ``*.db`` exist). "Existing" is asked
    of the filesystem the write will hit — the task's backend, via
    ``_target_regular_file_state`` — never the controller's disk alone (#122662).

    ``read_file`` auto-extracts .docx/.xlsx/.pptx (and PDF, via anydoc) to readable text, so the model
    plausibly believes it holds the file's contents and tries to write the edited text back with
    write_file/patch. A plain-text write can never produce a valid OOXML/OLE/ODF container, so that write
    silently destroys the document (port of nearai/ironclaw#7109).
    """
    ext = os.path.splitext(filepath)[1].lower()
    if has_opaque_document_extension(filepath):
        return (
            f"Refusing to write plain text to binary document '{filepath}' ({ext}). "
            "A text write cannot produce a valid document container and would "
            "corrupt the file (read_file showed you EXTRACTED text, not the real "
            "bytes). Use the microsoft-office skill or a library like "
            "python-docx/openpyxl/python-pptx via the terminal to create or edit "
            "this document.")
    # A -wal/-shm/-journal path is never a legitimate text target, even when
    # no sidecar exists yet: a checkpointed db has none on disk, and a garbage
    # WAL dropped next to a live database is picked up on the next open.
    if is_sqlite_sidecar(filepath):
        return (
            f"Refusing to write plain text to binary SQLite sidecar '{filepath}' ({ext}). "
            "A -wal/-shm/-journal file holds raw database pages that SQLite "
            "reads on the next open; text there corrupts the database. Use the "
            "sqlite3 CLI or a SQLite library via the terminal to modify the "
            "database instead.")
    # Overwriting an existing binary (PDF, image, archive, SQLite db, ...)
    # with text destroys it — the model only ever saw extracted or mojibake
    # text. Creating a NEW file with such an extension stays allowed: raw PDF
    # syntax is text-authorable and text fixtures named ``*.db`` exist.
    pdf = is_pdf_path(filepath)
    if pdf or has_binary_extension(filepath):
        state = _target_regular_file_state(filepath, task_id)
        if state == "exists":
            if pdf:
                return (
                    f"Refusing to overwrite existing PDF '{filepath}' with plain text. "
                    "read_file showed you EXTRACTED text, not the real bytes — writing "
                    "text back would destroy the document. Use the pdf skill or a PDF "
                    "library via the terminal to modify it. (Creating a NEW .pdf file "
                    "is allowed.)")
            return (
                f"Refusing to overwrite existing binary file '{filepath}' ({ext}) "
                "with plain text — read_file showed you extracted or mojibake "
                "text, not the real bytes, and writing text back would destroy "
                "the file. Use a binary-aware tool via the terminal to modify it "
                "(for SQLite databases, the sqlite3 CLI or a SQLite library). "
                "(Creating a NEW file with this extension is allowed.)")
        if state == "unavailable":
            # Fail closed: absence not proven on the filesystem the write would
            # hit, so proceeding could destroy a binary the guard never saw.
            return (
                f"Refusing to write to '{filepath}': could not establish whether "
                "the target file already exists where this write would execute "
                "(the terminal environment may be starting, unreachable, or was "
                "removed). The file was NOT modified — retry once the environment "
                "is reachable.")
    return None


# ── Internal display text must never be persisted as file content ────────
_READ_DEDUP_STATUS_MESSAGE = (
    "File unchanged since last read. The content from "
    "the earlier read_file result in this conversation is "
    "still current — refer to that instead of re-reading.")


_UNSET = object()


def _stale_overwrite_blocker(
    filepath: str,
    resolved: str | None,
    task_id: str,
    *,
    current_version: file_state.Version | None | object = _UNSET,
) -> str | None:
    """Reason write_file must NOT replace the existing file, else ``None``.

    Callers pass *current_version* minted by the target backend (``UNKNOWN`` for
    non-host backends, ``None`` when absent). Falls back to host snapshotting
    only when a direct caller omits *current_version*.
    """
    if file_state.guard_disabled() or not resolved:
        return None
    resolved_version: file_state.Version | None
    if current_version is _UNSET:
        snap = _file_version(resolved)
        resolved_version = file_state.version_from_snapshot(snap) if snap is not None else None
    elif current_version is None:
        resolved_version = None
    else:
        assert isinstance(current_version, str)
        resolved_version = file_state.Version(current_version)
    verdict = file_state.get_ledger().decide(task_id, resolved, resolved_version, whole_file=True)
    return verdict[1] if verdict is not None else None


def _stale_write_refusal(filepath: str, reason: str, resolved: str | None = None) -> dict:
    """Model-facing refusal payload for write_file; ``stale_write_blocked`` lets
    callers tell it apart from I/O errors."""
    result = {
        "error": (
            f"Refusing to overwrite {filepath}: {reason} "
            "The file was NOT modified. Reload the current contents with read_file "
            "(every page, for a file that needs offset/limit), merge the requested "
            "change, then call write_file again. For small edits, prefer patch so "
            "existing unrelated changes are preserved."),
        "stale_write_blocked": True,
        "path": filepath,
    }
    if resolved:
        result["resolved_path"] = resolved
    return result


def _is_internal_file_status_text(content: str) -> bool:
    """True when content is the read_file dedup status message, verbatim or lightly framed
    (contains the full message and is <=2x its length — a real file quoting it would be longer)."""
    if not isinstance(content, str):
        return False
    stripped = content.strip()
    return bool(stripped) and _READ_DEDUP_STATUS_MESSAGE in stripped and (
        len(stripped) <= 2 * len(_READ_DEDUP_STATUS_MESSAGE))


def _looks_like_read_file_line_numbered_content(content: str) -> bool:
    """True for content dominated by read_file's ``LINE_NUM|CONTENT`` display (>=60% of
    non-empty lines are consecutive numbered lines; a lone ``1|value`` is allowed)."""
    if not isinstance(content, str):
        return False
    lines = [line for line in content.splitlines() if line.strip()]
    if len(lines) < 2:
        return False
    numbered: list[int] = []
    for line in lines:
        prefix, sep, _rest = line.lstrip().partition("|")
        if sep and prefix.isdigit():
            numbered.append(int(prefix))
    if len(numbered) < 2 or len(numbered) / len(lines) < 0.6:
        return False
    consecutive_pairs = sum(1 for prev, current in itertools.pairwise(numbered) if current == prev + 1)
    return consecutive_pairs >= len(numbered) - 1


def _is_internal_file_tool_content(content: str) -> bool:
    """Return True when content is file-tool display text, not intended file bytes."""
    return _is_internal_file_status_text(content) or _looks_like_read_file_line_numbered_content(content)
