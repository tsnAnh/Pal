from __future__ import annotations

import pytest

from hermes_constants import get_hermes_home


@pytest.fixture
def home():
    path = get_hermes_home()
    path.mkdir(parents=True, exist_ok=True)
    return path
