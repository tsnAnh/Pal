"""Active-session registry file modes: closed to other users, open to a shared group home."""
import os
import stat

import pytest

from hermes_cli.active_sessions import try_acquire_active_session


@pytest.mark.platforms("posix")  # POSIX file modes
def test_registry_entries_are_never_readable_by_other_users(tmp_path):
    """The registry carries lease ids, so every write must leave the file and its
    directory closed to other users."""
    from hermes_cli.active_sessions import _read_entries, _write_entries

    lease, error = try_acquire_active_session(
        session_id="locked", surface="desktop", config={}, registry_home=tmp_path,
    )
    assert error is None
    try:
        registry = tmp_path / "runtime" / "active_sessions.json"
        assert stat.S_IMODE(os.stat(registry).st_mode) & 0o007 == 0
        assert stat.S_IMODE(os.stat(registry.parent).st_mode) & 0o007 == 0
        # An already-loose registry is tightened again on the next write.
        entries = _read_entries(registry, strict=True)  # reading strips the bits too
        os.chmod(registry, 0o644)
        _write_entries(registry, entries)
        assert stat.S_IMODE(os.stat(registry).st_mode) & 0o007 == 0
    finally:
        lease.release()


@pytest.mark.platforms("posix")  # POSIX file modes
def test_a_loose_registry_is_closed_on_read_without_a_write(tmp_path):
    """A reader must not leave a registry an older build made world-readable open
    until some later acquire/release rewrites it."""
    from hermes_cli.active_sessions import active_session_registry_snapshot

    lease, error = try_acquire_active_session(
        session_id="old-build", surface="desktop", config={}, registry_home=tmp_path,
    )
    assert error is None
    try:
        registry = tmp_path / "runtime" / "active_sessions.json"
        os.chmod(registry, 0o644)
        os.chmod(registry.parent, 0o755)
        assert active_session_registry_snapshot(tmp_path)[0]["lease_id"] == lease.lease_id
        assert stat.S_IMODE(os.stat(registry).st_mode) == 0o640
        assert stat.S_IMODE(os.stat(registry.parent).st_mode) == 0o750
    finally:
        lease.release()


@pytest.mark.platforms("posix")  # POSIX file modes
def test_shared_group_home_keeps_group_access_and_setgid(tmp_path):
    """The NixOS module runs Hermes with UMask 0007 under a setgid 2770 HERMES_HOME so
    hermes-group users share session fencing. Hardening against other users must only
    strip the 'other' bits: squashing to owner-only locks group members out of
    active_sessions.lock, and their CLI/gateway then run with no lease at all."""
    from hermes_cli.active_sessions import _read_entries, _write_entries

    home = tmp_path / "shared"
    home.mkdir()
    os.chmod(home, 0o2770)
    previous = os.umask(0o007)
    try:
        lease, error = try_acquire_active_session(
            session_id="team", surface="cli", config={}, registry_home=home,
        )
    finally:
        os.umask(previous)
    assert error is None
    try:
        runtime = home / "runtime"
        registry = runtime / "active_sessions.json"
        runtime_mode = os.stat(runtime).st_mode
        registry_mode = stat.S_IMODE(os.stat(registry).st_mode)
        assert stat.S_IMODE(runtime_mode) & 0o070 == 0o070
        assert stat.S_IMODE(runtime_mode) & 0o007 == 0
        assert registry_mode & 0o060 == 0o060
        assert registry_mode & 0o007 == 0
        # Linux hands a setgid parent's bit to a new subdirectory; macOS does not (its
        # directories take the parent's group anyway). Set it so both hosts test the strip,
        # under our own group: macOS drops setgid on chmod when the owner isn't in the group
        # (a CI basetemp under root:wheel /private/var/tmp).
        entries = _read_entries(registry, strict=True)
        os.chown(runtime, -1, os.getgid())
        os.chmod(runtime, 0o2777)
        _write_entries(registry, entries)
        assert stat.S_IMODE(os.stat(runtime).st_mode) == 0o2770
    finally:
        lease.release()
