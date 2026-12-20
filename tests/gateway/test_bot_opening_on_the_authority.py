from __future__ import annotations

import pytest

from agent.bot_opening import bot_opening_prelude
from hermes_constants import reset_hermes_home_override, set_hermes_home_override
from tests.fixtures.bot_opening_world import MODEL_REPLY, BotWorld


@pytest.fixture
def world_factory(tmp_path, monkeypatch):
    worlds = []

    def make(**kwargs):
        worlds.append(BotWorld(tmp_path, monkeypatch, **kwargs))
        return worlds[-1]

    yield make
    for world in worlds:
        world.close()


def test_the_authority_turn_plays_the_card_then_the_model_continues_on_the_answer(world_factory):
    world = world_factory()

    result = world.play(bot_opening_prelude(world.agent, [], hidden=True))

    assistant = next(row for row in world.rows() if row["role"] == "assistant")
    assert assistant["content"].startswith("Hi Sam, I'm Ada.")
    assert world.events == ["card", "model"]
    assert result["final_response"] == MODEL_REPLY
    assert not world.pending


def test_the_authority_plays_nothing_on_a_relaunch_or_a_typed_turn(world_factory):
    world = world_factory()

    assert bot_opening_prelude(world.agent, [{"role": "assistant", "content": "hi"}], hidden=True) is None
    assert bot_opening_prelude(world.agent, [], hidden=False) is None
    assert world.pending


def test_a_turn_bound_to_a_bot_reads_that_bots_flag_even_when_the_store_is_the_launch_homes(world_factory):
    world = world_factory(shared_launch_store=True)
    assert bot_opening_prelude(world.agent, [], hidden=True) is None

    token = set_hermes_home_override(str(world.profile))
    try:
        prelude = bot_opening_prelude(world.agent, [], hidden=True)
    finally:
        reset_hermes_home_override(token)
    world.play(prelude)

    assert world.events == ["card", "model"]
    assert not world.pending
