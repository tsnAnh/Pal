import pytest

from gateway import commitments as cm
from gateway import commitments_wake as wake
from gateway.commitments_capture import MESSAGE_PROMISE_TTL_SECONDS
from tests.gateway.test_commitments_wake import NOW, SCORECARD_OFF, TELEGRAM
from tests.gateway.test_commitments_wake import home as home_fixture

home = home_fixture


@pytest.fixture
def idle_home(home):
    (home / "config.yaml").write_text(SCORECARD_OFF, encoding="utf-8")
    wake.write_gate_script(home)
    return home


@pytest.fixture
def ledger_opens(monkeypatch):
    opens = []
    connect = cm._connect
    monkeypatch.setattr(cm, "_connect", lambda home: opens.append(1) or connect(home))
    return opens


def test_ticks_without_a_promise_do_not_reopen_the_ledger(idle_home, ledger_opens):
    for _ in range(3):
        assert wake.report_due(idle_home) == 0
    settled = len(ledger_opens)

    for _ in range(5):
        assert wake.report_due(idle_home) == 0

    assert len(ledger_opens) == settled


def test_a_promise_made_after_idle_ticks_is_settled_on_the_next_tick(idle_home):
    assert wake.report_due(idle_home) == 0
    assert wake.report_due(idle_home) == 0

    cm.promise(idle_home, event_key="m1", profile="main", text="Message to @other", owner_requested=False,
               due_at=None, route=TELEGRAM, now=NOW - MESSAGE_PROMISE_TTL_SECONDS - 1, subject="message:proc_1")

    assert wake.report_due(idle_home) == 0
    assert cm.list_active(idle_home) == []
