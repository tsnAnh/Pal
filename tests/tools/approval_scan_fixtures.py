import pytest

from tools import approval_context

SESSION = "scan-incomplete-human-only"
GREP = 'v=$(grep -o "[^\\"]*" f)'
BEAR_800 = "\n".join(rf'v=$(grep -o "\"f{i}\":\"[^\"]*\"" out.json)' if i % 2 == 0 else f'echo "step {i}"'
                     for i in range(800))
TEKNIUM_175 = "\n".join(['if [ -f "$f" ]; then v=$(grep -o "name=\\"[^\\"]*\\"" "$f" | head -1); '
                         'echo "$(date) $v" >> log.txt; fi'] * 175)
GREP_500 = "\n".join([GREP] * 500)
FORK_BOMB = ":()" + "{ :|:& };:"


def padded(lines: int, tail: str) -> str:
    return "\n".join([GREP] * lines + [tail])


@pytest.fixture
def gate(monkeypatch):
    monkeypatch.setenv("HERMES_INTERACTIVE", "1")
    monkeypatch.setenv("HERMES_SESSION_KEY", SESSION)
    for name in ("HERMES_GATEWAY_SESSION", "HERMES_EXEC_ASK", "HERMES_CRON_SESSION"):
        monkeypatch.delenv(name, raising=False)
    token = approval_context.set_current_session_key(SESSION)
    yield
    approval_context.reset_current_session_key(token)
