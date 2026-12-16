import pytest

from approval.gate import check_all_command_guards
from approval.detection.patterns import detect_hardline_command
from tests.tools.approval_scan_fixtures import BEAR_800, GREP_500, TEKNIUM_175


@pytest.mark.parametrize("command", [GREP_500, BEAR_800 + "\nrm -rf build/"], ids=["grep-500", "bear-800-rm"])
def test_an_unread_command_runs_where_somebody_is_present(command, scan_gate):
    assert check_all_command_guards(command, "local") == {"approved": True, "message": None}


@pytest.mark.parametrize("command", [TEKNIUM_175, GREP_500], ids=["teknium-175", "grep-500"])
def test_ordinary_long_scripts_are_not_hard_blocked(command, scan_gate):
    assert detect_hardline_command(command) == (False, None)
    assert check_all_command_guards(command, "local")["approved"] is True
