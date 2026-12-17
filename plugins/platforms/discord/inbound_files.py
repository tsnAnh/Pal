import logging
import os
import re
from dataclasses import dataclass, field
from typing import Any, Optional

from gateway.platforms.attachment_notices import AttachmentProblem, attachment_notice
from gateway.platforms.base import SUPPORTED_DOCUMENT_TYPES, _TEXT_INJECT_EXTENSIONS, cache_document_from_bytes_async

logger = logging.getLogger(__name__)

MAX_INLINE_TEXT_BYTES = 100 * 1024


@dataclass
class InboundMedia:
    urls: list[str] = field(default_factory=list)
    types: list[str] = field(default_factory=list)
    inlined: list[bool] = field(default_factory=list)
    injection: Optional[str] = None
    notices: list[str] = field(default_factory=list)


async def collect_attachment_media(adapter: Any, attachments: list, files_only: tuple | list = ()) -> InboundMedia:
    """Cache every attachment; ``inlined[i]`` is True only when attachment ``i``'s text was injected. ``files_only`` attachments are cached but never injected."""
    media = InboundMedia()
    for att in attachments:
        content_type = att.content_type or "unknown"
        if content_type.startswith("image/"):
            media.urls.append(await adapter._cache_simple_media(
                att, content_type, "image", {".jpg", ".jpeg", ".png", ".gif", ".webp"}, ".jpg"))
            media.types.append(content_type)
            media.inlined.append(False)
        elif content_type.startswith("audio/"):
            media.urls.append(await adapter._cache_simple_media(
                att, content_type, "audio", {".ogg", ".mp3", ".wav", ".webm", ".m4a"}, ".ogg"))
            media.types.append(content_type)
            media.inlined.append(False)
        else:
            await _add_document(adapter, att, content_type, media, inject=not any(att is f for f in files_only))
    return media


async def _add_document(adapter: Any, att: Any, content_type: str, media: InboundMedia, *, inject: bool = True) -> None:
    ext = ""
    if att.filename:
        _, ext = os.path.splitext(att.filename)
        ext = ext.lower()
    if not ext and content_type:
        mime_to_ext = {mime: suffix for suffix, mime in SUPPORTED_DOCUMENT_TYPES.items()}
        ext = mime_to_ext.get(content_type, "")
    in_allowlist = ext in SUPPORTED_DOCUMENT_TYPES
    # Any file type accepted (authorization is the gate); unknown types fall back to octet-stream.
    max_doc_bytes = adapter._discord_max_attachment_bytes()
    if max_doc_bytes and att.size and att.size > max_doc_bytes:
        logger.warning(
            "[Discord] Document too large (%s bytes > cap %s), skipping: %s", att.size, max_doc_bytes, att.filename)
        media.notices.append(attachment_notice(att.filename, AttachmentProblem.TOO_LARGE, max_doc_bytes))
        return
    try:
        raw_bytes = await adapter._cache_discord_document(att, ext)
        cached_path = await cache_document_from_bytes_async(raw_bytes, att.filename or f"document{ext or '.bin'}")
    except Exception as e:
        logger.warning("[Discord] Failed to cache document %s: %s", att.filename, e, exc_info=True)
        media.notices.append(attachment_notice(att.filename, AttachmentProblem.DOWNLOAD_FAILED))
        return
    if in_allowlist:
        doc_mime = SUPPORTED_DOCUMENT_TYPES[ext]
    else:
        # Untyped: source content_type, else octet-stream (agent knows it's binary).
        doc_mime = content_type if content_type and content_type != "unknown" else "application/octet-stream"
    media.urls.append(cached_path)
    media.types.append(doc_mime)
    media.inlined.append(False)
    logger.info("[Discord] Cached user %s: %s", "document" if in_allowlist else "attachment", cached_path)
    # Inject text for text-readable documents (capped at 100 KB). Gate on text-like
    # extension/MIME, NOT a blind UTF-8 decode (PDF/zip/docx have ASCII headers); other
    # types rely on ``gateway/run.py`` emitting a (sandbox-translated) path note.
    is_text = ext in _TEXT_INJECT_EXTENSIONS or (content_type or "").startswith("text/")
    if inject and is_text and len(raw_bytes) <= MAX_INLINE_TEXT_BYTES:
        try:
            text_content = raw_bytes.decode("utf-8")
        except UnicodeDecodeError:
            return
        display_name = re.sub(r"[^\w.\- ]", "_", att.filename or f"document{ext or '.txt'}")
        injection = f"[Content of {display_name}]:\n{text_content}"
        media.injection = f"{media.injection}\n\n{injection}" if media.injection else injection
        media.inlined[-1] = True
