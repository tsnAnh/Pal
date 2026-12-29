"""Browser uploads staged in a profile home, and the receipt ``file.attach`` redeems.

A staged file lives at ``<profile home>/uploads/web-<hex>-<name>`` and its ``staged_upload``
descriptor names that path, the profile home and this installation's id. The gateway's
``file.attach`` trusts the descriptor only after resolving it back to exactly that layout. The file
routes read a staged file back from this host by the same layout when the profile's workspace is an
SSH machine.

A named profile that is missing or deleted is refused on both sides by the rule every named-home
write follows (``hermes_constants.assert_named_profile_home_live`` / ``mkdir_under_hermes_home``):
an upload never recreates a deleted home, and a receipt from one is never redeemed.
"""

from __future__ import annotations

from contextlib import contextmanager, suppress
from datetime import datetime
from pathlib import Path
import re
import secrets
import shutil
from typing import BinaryIO

from fastapi import HTTPException

from hermes_constants import WEBAPP_ATTACHMENT_MAX_BYTES
from hermes_cli.install_identity import get_install_id
from hermes_cli.web_deps import late


_is_current_profile = late("_is_current_profile", "hermes_cli.web_server_profiles")
_resolve_profile_dir = late("_resolve_profile_dir", "hermes_cli.web_server_profiles")
_UPLOADS_DIR = "uploads"
_STAGED_PREFIX = "web-"
_CHUNK_BYTES = 1024 * 1024
_SAFE_FILENAME = re.compile(r"[^A-Za-z0-9._-]+")


def _safe_filename(value: str | None) -> str:
    name = Path(str(value or "attachment"))
    # Sanitizing the whole name would turn an all-non-ASCII stem into a
    # leading dot, then strip the extension separator needed by read_file.
    stem = _SAFE_FILENAME.sub("-", name.stem).strip(".-") or "attachment"
    suffix = _SAFE_FILENAME.sub("-", name.suffix).rstrip(".-")[:119]
    return stem[:120 - len(suffix)] + suffix


@contextmanager
def removed_on_failure(target: Path):
    """Unlink a partially published file; a cleanup error never masks the cause."""
    try:
        yield
    except BaseException:
        with suppress(OSError):
            target.unlink(missing_ok=True)
        raise


def resolve_upload_home(profile: str | None) -> Path:
    """Resolve the profile home an upload is published into, with ``_profile_scope``'s 400/404s.

    Without entering that scope: nothing here reads config or secrets, so an upload must not queue
    on its process-wide skills lock or wait on its secret-source hydration. A named home that is
    missing or deleted is a 404.
    """
    from hermes_constants import assert_named_profile_home_live, get_hermes_home

    if _is_current_profile(profile):
        home = get_hermes_home()
    else:
        home = _resolve_profile_dir(profile.strip())
    try:
        assert_named_profile_home_live(home)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Profile home is unavailable") from exc
    return home


def ensure_profile_subdir(
    home: Path,
    name: str,
    *,
    denied: str,
    failed: str,
    mode: int | None = None,
) -> Path:
    """``<home>/<name>``, created without ever recreating a missing or deleted named home.

    That case is a 404 (``mkdir_under_hermes_home``). Other directory errors are 403 *denied* and
    500 ``"<failed>: <exc>"``; *mode* is applied inside that mapping.
    """
    from hermes_constants import mkdir_under_hermes_home

    directory = home / name
    try:
        mkdir_under_hermes_home(directory)
        if mode is not None:
            directory.chmod(mode)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Profile was deleted during upload") from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=denied) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"{failed}: {exc}") from exc
    return directory


def publish_chat_media(
    source: bytes | BinaryIO, home: Path, directory: Path, stem: str, ext: str, *, fallback: str, failed: str,
) -> Path:
    """Write a validated chat image or clip as a new file in *directory*, the image cache of *home*.

    *source* is the bytes, or an open file that is copied in chunks. Errors map as in
    ``ensure_profile_subdir``, a write failure being 500 ``"<failed>: <exc>"``.
    """
    from hermes_constants import apply_secure_dir_policy, assert_named_profile_home_live

    denied = "Image directory is not writable"
    ensure_profile_subdir(
        home, str(directory.relative_to(home)), denied=denied, failed="Could not create image directory")
    apply_secure_dir_policy(directory, home=home)
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", stem).strip("._-") or fallback
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    target = directory / f"dashboard_{ts}_{secrets.token_hex(4)}_{stem}{ext}"
    with removed_on_failure(target):
        try:
            if isinstance(source, bytes):
                target.write_bytes(source)
            else:
                source.seek(0)
                with target.open("wb") as out:
                    shutil.copyfileobj(source, out, _CHUNK_BYTES)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=denied) from exc
        except OSError as exc:
            raise HTTPException(status_code=500, detail=f"{failed}: {exc}") from exc
        try:
            # A deletion recorded while the bytes were written wins: never report a path in it.
            assert_named_profile_home_live(home)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Profile was deleted during upload") from exc
    return target


def parse_staged_upload(descriptor: object) -> tuple[str, str]:
    """``(profile_home, path)`` of a descriptor this installation issued.

    Checked before the source is touched. A replacement backend at the same URL has a different
    install id, and the source bytes alone never authorize reuse.
    """
    if not isinstance(descriptor, dict):
        raise ValueError("invalid staged upload")
    install_id = get_install_id()
    if not install_id or descriptor.get("install_id") != install_id:
        raise ValueError("Staged attachment belongs to another Hermes backend; select the file again")
    raw_home = descriptor.get("profile_home")
    raw_path = descriptor.get("path")
    if not isinstance(raw_home, str) or not raw_home or not isinstance(raw_path, str) or not raw_path:
        raise ValueError("invalid staged upload source")
    return raw_home, raw_path


def resolve_staged_upload(home: Path, raw_path: str) -> Path:
    """The staged regular file *raw_path* names under *home*, within the browser size cap.

    The check is anchored on *home*, never on where the descriptor's path claims to point. A named
    *home* that is missing or deleted raises ``FileNotFoundError``: its receipts are void.
    """
    from hermes_constants import assert_named_profile_home_live

    assert_named_profile_home_live(home)
    source = Path(raw_path)
    if source.is_symlink():
        raise ValueError("staged upload is no longer a regular file")
    source = source.resolve(strict=True)
    if (
        source.parent != (home / _UPLOADS_DIR).resolve(strict=True)
        or not source.name.startswith(_STAGED_PREFIX)
        or not source.is_file()
    ):
        raise ValueError("staged upload is outside its source profile")
    if source.stat().st_size > WEBAPP_ATTACHMENT_MAX_BYTES:
        raise ValueError("staged upload exceeds the browser attachment size limit")
    return source


def is_staged_upload(home: Path, target: Path) -> bool:
    """Whether the resolved *target* is a file the upload route staged for *home*: a regular file
    directly in its uploads folder, named with the staged prefix."""
    try:
        uploads = (home / _UPLOADS_DIR).resolve(strict=True)
    except (OSError, RuntimeError):
        return False
    return target.parent == uploads and target.name.startswith(_STAGED_PREFIX) and target.is_file()
