"""An elevated detached Windows gateway moves to the desktop's normal token (#159572)."""

from __future__ import annotations


import pytest

from hermes_cli.gateway_windows_unelevated import ShellProcess, should_hand_to_shell


@pytest.mark.parametrize(("own_elevated", "shell", "expected"), [
    (True, ShellProcess(10, 1, True, False), True),     # filtered desktop of this user: move there
    (False, ShellProcess(10, 1, True, False), False),   # already unelevated
    (True, ShellProcess(10, 1, True, True), False),     # elevated desktop: every window attaches as is
    (True, ShellProcess(10, 1, True, None), False),     # unreadable shell token
    (True, ShellProcess(10, 1, False, False), False),   # another account's desktop: never its token
    (True, ShellProcess(10, 2, True, False), False),    # another session's desktop
    (True, ShellProcess(10, None, True, False), False),
    (True, None, False),                                # no desktop shell (session 0, before logon)
])
def test_only_this_users_filtered_desktop_in_this_session_takes_the_gateway(own_elevated, shell, expected):
    assert should_hand_to_shell(own_elevated=own_elevated, own_session=1, shell=shell) is expected
