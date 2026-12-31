from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field

_ALIAS = "__HERMES_CHILD_KEY"


@dataclass
class Lent:
    name: str
    value: str = field(repr=False)


_current: ContextVar[Lent | None] = ContextVar("lent_child_secret", default=None)


@contextmanager
def giving(secret: Lent | None) -> Iterator[None]:
    """Wrap only the spawn: whatever else runs inside the block would be given the secret too."""
    if secret is None:
        yield
        return
    held = Lent(secret.name, secret.value)
    token = _current.set(held)
    try:
        yield
    finally:
        # Threads started meanwhile hold a copy of this context, so the holder itself is emptied.
        held.value = ""
        _current.reset(token)


def withhold() -> None:
    _current.set(None)


def _lent() -> Lent | None:
    held = _current.get()
    return held if held is not None and held.value else None


def child_env() -> dict[str, str]:
    """An alias ``export_line`` renames inside the script: a session snapshot or rc file that sets the same
    name cannot replace it, and the value never rides argv."""
    held = _lent()
    return {_ALIAS: held.value} if held else {}


def export_line() -> str:
    held = _lent()
    return f'builtin export {held.name}="${_ALIAS}" || exit 126; builtin unset {_ALIAS}' if held else ""


def for_background(command: str, *, output_file: object) -> str:
    if not (export := export_line()):
        return command
    if output_file:
        raise RuntimeError(  # its output would reach that file unmasked
            "A background command cannot take an API key in this session; run it in the foreground.")
    return f"{export}\n{command}"


def named_env() -> dict[str, str]:
    held = _lent()
    return {held.name: held.value} if held else {}
