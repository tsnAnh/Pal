from __future__ import annotations

import pytest

from tools.connector_access import hosted
from tools.connector_access.record import AccessUnreadable


@pytest.fixture
def service(monkeypatch):
    answers = [frozenset({"gmail"})]

    def read():
        if isinstance(answers[-1], Exception):
            raise answers[-1]
        return answers[-1]

    monkeypatch.setattr(hosted, "_seen", {})
    monkeypatch.setattr(hosted, "_available", lambda: True)
    monkeypatch.setattr(hosted, "read_connected", read)
    monkeypatch.setattr(hosted, "FRESH_SECONDS", -1.0)
    return answers


def test_an_outage_keeps_the_apps_last_seen_connected(service):
    assert hosted.connected(wait=5) == {"gmail"}
    service.append(AccessUnreadable("made-up outage"))
    assert hosted.connected(wait=5, fresh=True) == {"gmail"}


def test_a_later_look_finds_a_newly_connected_app(service):
    assert hosted.connected(wait=5) == {"gmail"}
    service.append(frozenset({"gmail", "slack"}))
    assert hosted.connected(wait=5, fresh=True) == {"gmail", "slack"}
