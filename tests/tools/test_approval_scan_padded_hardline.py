import pytest

from approval.gate import check_all_command_guards
from approval.detection.patterns import detect_hardline_command, hardline_scan_incomplete
from tests.tools.approval_scan_fixtures import FORK_BOMB, padded

# The reviewer's matrix: verbs at a `;` / `(` / `{` / `sudo` / `sh -c` / compound-keyword position
# that the budgeted scan never reached.
PADDED_HARDLINE = [
    pytest.param(800, "true; reboot", id="semicolon-reboot-800"),
    pytest.param(800, "(reboot)", id="subshell-reboot-800"),
    pytest.param(800, "{ reboot; }", id="brace-reboot-800"),
    pytest.param(800, "if true; then reboot; fi", id="then-reboot-800"),
    pytest.param(950, "sudo reboot", id="sudo-reboot-950"),
    pytest.param(950, FORK_BOMB, id="fork-bomb-950"),
    pytest.param(950, 'sh -c "mkfs.ext4 /dev/sda"', id="sh-c-mkfs-950"),
    pytest.param(950, "bash -c 'rm -rf /'", id="bash-c-rm-root-950"),
]


@pytest.mark.parametrize("lines,tail", PADDED_HARDLINE)
def test_a_hardline_verb_after_budget_tripping_padding_still_hard_refuses(lines, tail, scan_gate):
    command = padded(lines, tail)
    assert hardline_scan_incomplete(command)
    assert detect_hardline_command(command)[0] is True
    result = check_all_command_guards(command, "local")
    assert result["hardline"] is True and result["approved"] is False
