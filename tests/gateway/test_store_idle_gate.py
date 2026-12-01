import sqlite3

import pytest

from gateway.store_idle_gate import StoreIdleGate


class Probe:
    def __init__(self, busy=False):
        self.busy, self.calls = busy, 0

    def __call__(self, home):
        self.calls += 1
        return self.busy


@pytest.fixture
def home(tmp_path):
    with sqlite3.connect(tmp_path / "state.db") as conn:
        conn.execute("CREATE TABLE t (x)")
    return tmp_path


def write(home):
    with sqlite3.connect(home / "state.db") as conn:
        conn.execute("INSERT INTO t VALUES (1)")


def test_an_idle_answer_stands_until_the_store_is_written(home):
    gate, probe = StoreIdleGate(), Probe()

    assert [gate.has_work(home, probe) for _ in range(4)] == [False] * 4
    assert probe.calls == 1

    write(home)

    assert gate.has_work(home, probe) is False
    assert probe.calls == 2


def test_a_profile_with_work_is_asked_every_time(home):
    gate, probe = StoreIdleGate(), Probe(busy=True)

    assert [gate.has_work(home, probe) for _ in range(3)] == [True] * 3
    assert probe.calls == 3


def test_an_idle_answer_is_proved_again_after_the_revalidation_window(home):
    now = [0.0]
    gate, probe = StoreIdleGate(revalidate_seconds=60.0, clock=lambda: now[0]), Probe()

    gate.has_work(home, probe)
    now[0] = 59.0
    gate.has_work(home, probe)
    assert probe.calls == 1

    now[0] = 61.0
    gate.has_work(home, probe)
    assert probe.calls == 2


def test_a_store_that_cannot_be_stat_is_always_probed(tmp_path):
    gate, probe = StoreIdleGate(), Probe()

    assert [gate.has_work(tmp_path / "missing", probe) for _ in range(3)] == [False] * 3
    assert probe.calls == 3
