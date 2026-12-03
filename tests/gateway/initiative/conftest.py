import pytest

from gateway import reach_log
from tests.gateway.initiative.harness import ON, Clock, FakeCollector, FakeTurns, Pushes, make_engine, write_config
from tests.gateway.reach_harness import make_home


@pytest.fixture
def home(tmp_path, monkeypatch):
    path = make_home(tmp_path, "profile", ON)
    monkeypatch.setenv("HERMES_HOME", str(path))
    import hermes_time
    hermes_time.reset_cache()
    reach_log._recovered.clear()
    return path


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def turns():
    return FakeTurns()


@pytest.fixture
def collector():
    return FakeCollector()


@pytest.fixture
def pushes():
    return Pushes()


@pytest.fixture
def engine(collector, turns, clock, pushes):
    return make_engine({"fake": collector}, turns, clock, pushes)
