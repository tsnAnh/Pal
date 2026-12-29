import logging
import os
import re
from dataclasses import dataclass, field
from typing import Any

import httpx

from gateway.platforms.attachment_notices import AttachmentProblem, AttachmentRejected, attachment_notice
from gateway.platforms.base import (
    SUPPORTED_DOCUMENT_TYPES, SUPPORTED_VIDEO_TYPES, _TEXT_INJECT_EXTENSIONS, cache_document_from_bytes_async,
    cache_video_from_bytes_async, get_inbound_media_max_bytes)
from gateway.platforms.helpers import inline_document_text

try:
    from .adapter_audience import context_trust_tag
    from .adapter_authorship import attachment_label, not_senders_file
    from .adapter_forwarded import files_with_forwarded
except ImportError:  # pragma: no cover - plugin loaded outside package context
    from adapter_audience import context_trust_tag  # type: ignore
    from adapter_authorship import attachment_label, not_senders_file  # type: ignore
    from adapter_forwarded import files_with_forwarded  # type: ignore

logger = logging.getLogger(__name__)

MAX_DOCUMENT_BYTES = 20 * 1024 * 1024
MAX_THREAD_ROOT_FILES = 4
MAX_INLINE_TEXT_BYTES = 100 * 1024
FILE_SCOPE = "files:read"
FILE_SCOPE_STATUS = (
    "Files shared in Slack can't be opened: this app is missing the files:read permission. Add it to the "
    "app's bot permissions, then reinstall the app to your workspace.")

AUDIO_MIME_TO_EXT = {
    "audio/ogg": ".ogg", "audio/opus": ".ogg", "audio/mpeg": ".mp3", "audio/mp3": ".mp3",
    "audio/wav": ".wav", "audio/x-wav": ".wav", "audio/webm": ".webm", "audio/mp4": ".m4a",
    "audio/x-m4a": ".m4a", "audio/m4a": ".m4a", "audio/aac": ".m4a", "audio/flac": ".flac",
    "audio/x-flac": ".flac"}

# Extensions Whisper-family STT accepts (in sync with tools/transcription_tools.SUPPORTED_FORMATS).
STT_SUPPORTED_EXTS = frozenset(
    {".mp3", ".mp4", ".mpeg", ".mpga", ".m4a", ".wav", ".webm", ".ogg", ".aac", ".flac"})

# Cached extension → ``audio/*`` mimetype for ``video/mp4``-mislabeled voice clips (the STT gate
# keys on the ``audio/`` prefix). Unmapped → ``audio/mp4``.
EXT_TO_AUDIO_MIME = {
    ".mp4": "audio/mp4", ".m4a": "audio/mp4", ".mp3": "audio/mpeg", ".mpeg": "audio/mpeg",
    ".mpga": "audio/mpeg", ".wav": "audio/wav", ".webm": "audio/webm", ".ogg": "audio/ogg",
    ".aac": "audio/aac", ".flac": "audio/flac"}

_GONE_CODES = frozenset({"file_not_found", "file_deleted"})
_REFUSED_CODES = frozenset({
    "access_denied", "file_access_denied", "no_permission", "not_allowed_token_type", "restricted_action",
    "not_authed", "invalid_auth", "account_inactive", "token_revoked"})
_AUDIO_KINDS = frozenset({"audio", "voice clip"})


class SlackSignInPage(ValueError):
    pass


class SlackFileTooLarge(ValueError):
    """The streaming cap stopped a Slack file; ``limit`` is the cap that was enforced."""

    def __init__(self, exc: ValueError, limit: int):
        super().__init__(str(exc))
        self.limit = limit


@dataclass(frozen=True)
class ThreadRoot:
    files: tuple[dict, ...] = ()
    trusted: bool = False


@dataclass(frozen=True)
class CachedFile:
    path: str
    media_type: str
    injection: str = ""


@dataclass
class InboundMedia:
    text: str
    urls: list[str] = field(default_factory=list)
    types: list[str] = field(default_factory=list)
    inlined: list[bool] = field(default_factory=list)
    notices: list[str] = field(default_factory=list)
    shares_files: bool = False


def granted_scopes(auth_response: Any) -> frozenset[str]:
    headers = getattr(auth_response, "headers", None) or {}
    raw = headers.get("x-oauth-scopes") or headers.get("X-OAuth-Scopes") or ""
    return frozenset(scope.strip() for scope in raw.split(",") if scope.strip())


def resolve_audio_ext(file_obj: dict[str, Any], mimetype: str) -> str:
    """Pick a cache extension matching an inbound audio file's bytes.
    Order: STT-accepted filename ext → mimetype lookup → ``.m4a``. Never ``.ogg``: OpenAI rejects
    MP4/AAC bytes whose extension claims Ogg."""
    name_ext = os.path.splitext((file_obj.get("name") or "").strip())[1].lower()
    if name_ext in STT_SUPPORTED_EXTS:
        return name_ext
    mime_key = (mimetype or "").split(";", 1)[0].strip().lower()
    return AUDIO_MIME_TO_EXT.get(mime_key, ".m4a")


def is_voice_clip(file_obj: dict[str, Any]) -> bool:
    """True for audio-only voice clips (``slack_audio`` subtype or ``audio_message*`` name).
    Slack sometimes reports them as ``video/mp4``, which would misroute them to video understanding
    instead of STT."""
    # slack_video clips carry a real video track — deliberately NOT matched.
    return (file_obj.get("subtype") or "").strip().lower() == "slack_audio" or (
        file_obj.get("name") or "").strip().lower().startswith("audio_message")


def file_kind(file_obj: dict[str, Any]) -> str:
    mimetype = str(file_obj.get("mimetype") or "")
    for prefix in ("image", "audio"):
        if mimetype.startswith(prefix + "/"):
            return prefix
    if mimetype.startswith("video/"):
        return "voice clip" if is_voice_clip(file_obj) else "video"
    return "document"


def attachment_limit(kind: str) -> int:
    """Byte limit for one inbound file of ``kind``: ``gateway.max_inbound_media_bytes`` (``0`` = no
    cap), and for documents also Slack's 20 MB bot upload cap."""
    media_cap = max(0, get_inbound_media_max_bytes())
    if kind != "document":
        return media_cap
    return min(media_cap, MAX_DOCUMENT_BYTES) if media_cap else MAX_DOCUMENT_BYTES


def error_code(failure: Any) -> str:
    response = getattr(failure, "response", failure)
    return str(response.get("error") or "") if hasattr(response, "get") else ""


def file_problem(failure: Any, *, lacks_scope: bool) -> AttachmentProblem:
    if isinstance(failure, AttachmentRejected):
        return failure.problem
    if isinstance(failure, SlackFileTooLarge):  # streaming cap: size missing or understated
        return AttachmentProblem.TOO_LARGE
    code = error_code(failure)
    status = failure.response.status_code if isinstance(failure, httpx.HTTPStatusError) else 0
    if code == "missing_scope":
        return AttachmentProblem.SCOPE_MISSING
    if code in _GONE_CODES or status == 404:
        return AttachmentProblem.GONE
    if code in _REFUSED_CODES:
        return AttachmentProblem.NO_ACCESS
    if status in (401, 403) or isinstance(failure, SlackSignInPage):
        return AttachmentProblem.SCOPE_MISSING if lacks_scope else AttachmentProblem.NO_ACCESS
    return AttachmentProblem.DOWNLOAD_FAILED


async def thread_root(
    adapter: Any, *, channel_id: str, thread_ts: str, team_id: str, requester_id: str, chat_type: str
) -> ThreadRoot:
    cached = adapter._thread_context_cache.get(adapter._thread_cache_key(channel_id, thread_ts, team_id))
    root = adapter._thread_root_message(cached.messages, thread_ts) if cached else None
    files = files_with_forwarded(root.get("files"), root.get("attachments")) if root else []
    if not files:
        return ThreadRoot()
    author = root.get("user") or ""
    trusted = bool(author) and not adapter._event_declares_bot_sender(root) and (
        author == requester_id or not await context_trust_tag(
            adapter, root, msg_user=author, team_id=team_id, channel_id=channel_id, chat_type=chat_type,
            thread_ts=thread_ts))
    return ThreadRoot(tuple(files), trusted)


async def _resolve_stub(adapter: Any, file_obj: dict, channel_id: str, team_id: str) -> dict:
    file_id = file_obj.get("id")
    if not file_id:
        raise AttachmentRejected(AttachmentProblem.NO_ACCESS)
    response = await adapter._get_client(channel_id, team_id=team_id).files_info(file=file_id)
    if not response.get("ok"):
        raise AttachmentRejected(file_problem(response, lacks_scope=adapter._lacks_file_scope(team_id)))
    return response["file"]


async def _cache_document(adapter: Any, file_obj: dict, url: str, team_id: str) -> CachedFile:
    """Any extension is accepted (authorization is the gate); Slack's bot upload cap is 20 MB;
    small text-like files are injected."""
    mimetype = file_obj.get("mimetype", "")
    original_name = file_obj.get("name", "")
    ext = os.path.splitext(original_name)[1].lower() if original_name else ""
    if not ext and mimetype:
        ext = {mime: suffix for suffix, mime in SUPPORTED_DOCUMENT_TYPES.items()}.get(mimetype, "")
    raw = await adapter._download_slack_file_bytes(url, team_id=team_id, max_bytes=attachment_limit("document"))
    path = await cache_document_from_bytes_async(raw, original_name or f"document{ext or '.bin'}")
    media_type = SUPPORTED_DOCUMENT_TYPES.get(ext, mimetype or "application/octet-stream")
    logger.debug("[Slack] Cached user document: %s (%s)", path, media_type)
    injection = ""
    is_text = ext in _TEXT_INJECT_EXTENSIONS or mimetype.startswith("text/")
    if is_text and len(raw) <= MAX_INLINE_TEXT_BYTES:
        try:
            display_name = re.sub(r"[^\w.\- ]", "_", original_name or f"document{ext or '.txt'}")
            injection = f"[Content of {display_name}]:\n{raw.decode('utf-8')}"
        except UnicodeDecodeError:
            pass  # Binary content, skip injection
    return CachedFile(path, media_type, injection)


async def _cache_file(adapter: Any, file_obj: dict, team_id: str) -> CachedFile:
    """A reported size over the limit (unknown size: documents only) is refused before the download opens;
    a missing or understated size is still capped while streaming."""
    url = file_obj.get("url_private_download") or file_obj.get("url_private", "")
    if not url:
        gone = file_obj.get("mode") == "tombstone"
        raise AttachmentRejected(AttachmentProblem.GONE if gone else AttachmentProblem.NO_ACCESS)
    kind, mimetype = file_kind(file_obj), file_obj.get("mimetype", "unknown")
    size, limit = file_obj.get("size"), attachment_limit(kind)
    if kind == "document" and not size:
        raise AttachmentRejected(AttachmentProblem.DOWNLOAD_FAILED)
    if isinstance(size, int) and limit and size > limit:
        raise AttachmentRejected(AttachmentProblem.TOO_LARGE, limit)
    if kind == "image":
        ext = "." + mimetype.split("/")[-1].split(";")[0]
        if ext not in {".jpg", ".jpeg", ".png", ".gif", ".webp"}:
            ext = ".jpg"
        return CachedFile(await adapter._download_slack_file(url, ext, team_id=team_id), mimetype)
    if kind in _AUDIO_KINDS:
        ext = resolve_audio_ext(file_obj, mimetype)
        path = await adapter._download_slack_file(url, ext, audio=True, team_id=team_id)
        if kind == "audio":
            return CachedFile(path, mimetype)
        # Voice clips are audio-only MP4 Slack may label video/mp4; cache
        # as audio/* so the gateway routes to STT, not video understanding.
        logger.debug("[Slack] Cached voice clip (mislabeled %s) as audio: %s", mimetype, path)
        return CachedFile(path, EXT_TO_AUDIO_MIME.get(ext, "audio/mp4"))
    if kind == "video":
        ext = os.path.splitext(file_obj.get("name", ""))[1].lower()
        if ext not in SUPPORTED_VIDEO_TYPES:
            mime_to_ext = {mime: suffix for suffix, mime in SUPPORTED_VIDEO_TYPES.items()}
            ext = mime_to_ext.get(mimetype.split(";", 1)[0].lower(), ".mp4")
        raw = await adapter._download_slack_file_bytes(url, team_id=team_id)
        path = await cache_video_from_bytes_async(raw, ext=ext)
        logger.debug("[Slack] Cached user video: %s", path)
        return CachedFile(path, SUPPORTED_VIDEO_TYPES.get(ext, mimetype or "video/mp4"))
    return await _cache_document(adapter, file_obj, url, team_id)


async def collect_inbound_media(
    adapter: Any, event: dict, *, channel_id: str, team_id: str, text: str, root: ThreadRoot
) -> InboundMedia:
    """Download and cache the thread root's files, then the message's own. Small text-like documents are
    injected into ``text`` and flagged in ``inlined``; a file that cannot be had becomes a notice.
    Root images stay quiet on failure: the thread context already names them."""
    own_files = files_with_forwarded(event.get("files"), event.get("attachments"))
    media = InboundMedia(text, shares_files=any(file_kind(f) not in _AUDIO_KINDS for f in own_files))
    root_taken = 0
    not_senders = not_senders_file(event)
    for position, (file_obj, own) in enumerate([*((f, False) for f in root.files), *((f, True) for f in own_files)]):
        if not own and root_taken >= MAX_THREAD_ROOT_FILES:
            continue
        try:
            if file_obj.get("file_access") == "check_file_info":
                file_obj = await _resolve_stub(adapter, file_obj, channel_id, team_id)
            if not own and not root.trusted and file_kind(file_obj) != "image":
                continue
            cached = await _cache_file(adapter, file_obj, team_id)
        except Exception as exc:
            problem = file_problem(exc, lacks_scope=adapter._lacks_file_scope(team_id))
            logger.warning(
                "[Slack] Attachment %s unavailable: %s (%s)", file_obj.get("id") or "unknown", problem.name,
                error_code(exc) or type(exc).__name__, exc_info=True)
            if own or (root.trusted and file_kind(file_obj) != "image"):
                limit = exc.limit_bytes if isinstance(exc, AttachmentRejected) else getattr(exc, "limit", 0)
                media.notices.append(attachment_notice(file_obj.get("name") and attachment_label(file_obj), problem, limit))
            continue
        root_taken += not own
        injection = "" if own and not_senders(position - len(root.files), file_obj) else cached.injection
        media.urls.append(cached.path)
        media.types.append(cached.media_type)
        media.text, (inlined,) = inline_document_text(media.text, injection, [bool(injection)])
        media.inlined.append(inlined)
    return media
