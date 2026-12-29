"""Attachment display names and the agent-facing file/document notes of an inbound message (moved out of ``gateway/run_inbound.py``).

Bound onto ``GatewayRunner`` through ``GatewayInboundMixin``.
"""

from __future__ import annotations

import os
import re
from collections.abc import Container, Iterator
from typing import Optional

from gateway.inbound_documents import SharedDocument
from gateway.platforms.event import MessageEvent, clean_attachment_filename

# ``RelayMediaClient.download`` temp-file prefix: the rest of such a basename is random, not a name.
_RELAY_MEDIA_PREFIX = "relay_media_"
_UNKNOWN_ATTACHMENT_NAME = "(original filename unknown)"


class GatewayInboundAttachmentNotesMixin:
    @staticmethod
    def _inbound_attachment_display_name(path: str, original_name: str = "") -> tuple[str, str | None]:
        """``(display_name, agent_visible_path)``. The display name is the adapter-supplied
        original name when known (``MessageEvent.media_filenames``), else parsed from the native
        cache filename ``<id>_<id>_<original>``. A relay temp file (``relay_media_<random>``)
        carries no name, so it is labelled unknown rather than shown as the random basename.
        The path is translated to the in-container mount under a Docker backend, None when the sandbox cannot read it."""
        from terminal_backends.credential_files import to_agent_visible_cache_path
        basename = os.path.basename(path)
        name = clean_attachment_filename(original_name)
        visible = to_agent_visible_cache_path(path, host_spill=os.path.isabs(path))
        if not name and basename.startswith(_RELAY_MEDIA_PREFIX):
            return _UNKNOWN_ATTACHMENT_NAME, visible
        if not name:
            parts = basename.split("_", 2)
            name = parts[2] if len(parts) >= 3 else basename
        return re.sub(r'[^\w.\- ]', '_', name), visible

    @staticmethod
    def _inbound_original_names(event: MessageEvent) -> dict[str, str]:
        """``{path: original_name}`` for the attachments whose original name the adapter kept."""
        names = getattr(event, "media_filenames", None) or []
        return {p: n for p, n in zip(event.media_urls or [], names) if n}

    @classmethod
    def _prepend_inbound_media_file_notes(
        cls, message_text: str, audio_file_paths: list[str], video_paths: list[str],
        original_names: Optional[dict[str, str]] = None,
    ) -> str:
        """Prepend a path-pointing note per audio-file / video attachment (content is not inlined)."""
        names = original_names or {}
        for kind, noun, verb, tool, paths in (
            ("an audio file attachment", "audio", "transcribe or process", "a transcription or media tool", audio_file_paths),
            ("a video attachment", "video", "inspect or process", "a video analysis or media tool", video_paths),
        ):
            for _path in paths:
                _display, _agent_path = cls._inbound_attachment_display_name(_path, names.get(_path, ""))
                if _agent_path is None:
                    message_text = f"[The user sent {kind}: '{_display}'. File unavailable in this sandbox.]\n\n{message_text}"
                    continue
                message_text = (
                    f"[The user sent {kind}: '{_display}'. "
                    f"It is saved at: {_agent_path}. "
                    f"Its content is not inlined here. If the user's request involves "
                    f"what the {noun} contains, {verb} it yourself — for "
                    f"example by passing the path to {tool} — "
                    f"instead of asking the user to describe it. Only ask what to do "
                    f"with it if their intent is genuinely unclear.]"
                    f"\n\n{message_text}"
                )
        return message_text

    @classmethod
    def _inbound_documents(cls, event: MessageEvent) -> Iterator[SharedDocument]:
        """Every attachment not routed as image/audio/video."""
        from gateway.run import _event_media_is_audio, _event_media_is_image, _event_media_is_video
        import mimetypes as _mimetypes

        _TEXT_EXTENSIONS = {".txt", ".md", ".csv", ".log", ".json", ".xml", ".yaml", ".yml", ".toml", ".ini", ".cfg"}
        inline_flags = getattr(event, "media_text_inlined", None) or []
        names = getattr(event, "media_filenames", None) or []
        for i, path in enumerate(event.media_urls or []):
            # A document mixed into a PHOTO/VOICE message (message-level type != DOCUMENT) still
            # reaches the agent; only genuine non-media files get a note.
            if any(f(event, i) for f in (_event_media_is_image, _event_media_is_audio, _event_media_is_video)):
                continue
            mtype = event.media_types[i] if i < len(event.media_types) else ""
            if mtype in {"", "application/octet-stream"}:
                _is_text = os.path.splitext(path)[1].lower() in _TEXT_EXTENSIONS
                mtype = "text/plain" if _is_text else (_mimetypes.guess_type(path)[0] or "application/octet-stream")
            # Every accepted file gets a note — a non-text/non-application MIME (font/*, model/*)
            # must still tell the agent the file exists.
            display_name, agent_path = cls._inbound_attachment_display_name(
                path, names[i] if i < len(names) else "")
            # Only an adapter that injected the text says so; an unflagged file (LINE, Signal, ...) is not inlined.
            inline_flag = inline_flags[i] if i < len(inline_flags) else None
            yield SharedDocument(i, path, display_name, agent_path, mtype, inline_flag is True)

    @classmethod
    def _prepend_inbound_document_notes(
        cls, event: MessageEvent, message_text: str, previewed: Container[int] = ()) -> str:
        """Prepend a context note per document; ``previewed`` indexes have their text appended to the turn."""
        from gateway.run import _build_document_context_note
        for document in cls._inbound_documents(event):
            context_note = _build_document_context_note(
                document.name, document.agent_path, document.mime_type,
                content_inlined=document.inlined or document.index in previewed)
            message_text = f"{context_note}\n\n{message_text}"
        return message_text
