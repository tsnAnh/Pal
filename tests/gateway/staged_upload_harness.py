from __future__ import annotations

import os
import secrets
from pathlib import Path

from hermes_cli.install_identity import get_install_id


def staged_receipt(profile_home: Path, payload: bytes, filename: str) -> dict:
    root = Path(profile_home) / "uploads"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = root / f"web-{secrets.token_hex(8)}-{filename}"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(payload)
    return {"install_id": get_install_id(), "path": str(path), "profile_home": str(profile_home)}
