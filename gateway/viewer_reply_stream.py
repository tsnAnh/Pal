"""The reply text a local viewer sees while a turn streams, with silence markers held back."""

from __future__ import annotations

from typing import Callable

from gateway.response_filters import SilenceMarkerStreamHold


class ViewerReplyStream:
    """Holds text back while it could still be a silence marker, as the in-process TUI does.

    A viewer keeps streamed text when ``message.complete`` is empty, so a marker that went out as a
    delta stays on screen."""

    def __init__(self, publish: Callable[[str], bool], watched: Callable[[], bool]) -> None:
        self._publish = publish
        self._watched = watched
        self._hold = SilenceMarkerStreamHold()

    def feed(self, text: str) -> bool:
        """Show what is safe of *text*; True when a viewer took it, or will once it is released."""
        shown = self._hold.feed(text)
        return self._publish(shown) if shown else self._watched()

    def close_segment(self) -> None:
        """Release a held line that never became a marker and start the next segment."""
        rest = self._hold.finish()
        self._hold = SilenceMarkerStreamHold()
        if rest:
            self._publish(rest)
