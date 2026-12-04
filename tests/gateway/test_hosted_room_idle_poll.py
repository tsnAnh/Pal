import threading
import time

import pytest

from tests.gateway.test_session_group_peers import gateway as gateway_fixture
from tui_gateway.hosted_room_driver import HostedRoomRuntime

gateway = gateway_fixture

MEMBERS = [{"member_id": "host", "profile": "default", "handle": "host"},
           {"member_id": "guest", "profile": "default", "handle": "guest"}]


def passes(runtime) -> int:
    return HostedRoomRuntime.status(runtime)["cycles"]


def wait_for(predicate, timeout=10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("condition was not reached before timeout")


@pytest.fixture
def idle_runtime(gateway, monkeypatch):
    service, rooms = gateway.service, gateway.db.hosted_rooms
    reads = []
    owned_rooms = type(rooms).owned_rooms
    monkeypatch.setattr(type(rooms), "owned_rooms", lambda self: reads.append(1) or owned_rooms(self))
    runtime = service.runtime
    runtime.poll_interval_seconds = runtime.idle_poll_interval_seconds = 0.02
    service.start()
    yield service, runtime, reads
    assert runtime.stop(timeout=5.0)


def test_idle_passes_do_not_read_the_room_store(idle_runtime):
    _service, runtime, reads = idle_runtime
    wait_for(lambda: passes(runtime) >= 3)
    settled_reads = len(reads)
    started = passes(runtime)

    wait_for(lambda: passes(runtime) >= started + 30)

    assert len(reads) == settled_reads


def test_first_room_written_without_a_wakeup_is_picked_up(idle_runtime):
    service, runtime, _reads = idle_runtime
    wait_for(lambda: passes(runtime) >= 3)
    prepared = threading.Event()
    runtime.prepare_room = lambda binding: prepared.set()

    service.insert_room(room_id="late", name="Late", owner="owner", members=MEMBERS)

    assert prepared.wait(10.0)


def test_a_write_the_first_read_missed_is_still_picked_up(gateway, idle_runtime, monkeypatch):
    service, runtime, _reads = idle_runtime
    wait_for(lambda: passes(runtime) >= 4)
    rooms = type(gateway.db.hosted_rooms)
    owned_rooms, missed, prepared = rooms.owned_rooms, [], threading.Event()

    def not_yet_visible(self):
        found = owned_rooms(self)
        if found and not missed:
            missed.append(1)
            return type(found)()
        return found

    monkeypatch.setattr(rooms, "owned_rooms", not_yet_visible)
    runtime.prepare_room = lambda binding: prepared.set()

    service.insert_room(room_id="raced", name="Raced", owner="owner", members=MEMBERS)

    assert prepared.wait(10.0)
    assert missed


def test_wakeup_ends_a_parked_idle_wait(idle_runtime):
    service, runtime, _reads = idle_runtime
    wait_for(lambda: passes(runtime) >= 3)
    runtime.idle_poll_interval_seconds = 3600.0
    parked = passes(runtime) + 1
    wait_for(lambda: passes(runtime) >= parked)
    prepared = threading.Event()
    runtime.prepare_room = lambda binding: prepared.set()

    service.insert_room(room_id="now", name="Now", owner="owner", members=MEMBERS)
    runtime.wakeup()

    assert prepared.wait(10.0)
