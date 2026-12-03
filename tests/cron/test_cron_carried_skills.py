"""A scheduled run that carries its skills in its task loads them once, and its system prompt says so."""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from agent.system_prompt import build_system_prompt_parts
from cron.scheduler import CARRIED_SKILLS_KEY, _build_job_prompt, _CronRunScope
from tools import skills_tool
from tools.skills_tool_dedup import _skill_view_tracker

INDEX = "## Skills\n<available_skills>\n- triage: Triage tickets\n</available_skills>"
BODY = "SKILL-BODY-LINE"
LINKED = "LINKED-REFERENCE-LINE"


@pytest.fixture
def triage_skill(tmp_path, monkeypatch):
    from agent import skill_bundles, skill_commands

    skills_dir = tmp_path / "skills"
    skill_dir = skills_dir / "triage"
    (skill_dir / "references").mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(f"---\nname: triage\ndescription: Triage tickets\n---\n\n# triage\n\n{BODY}\n")
    (skill_dir / "references" / "api.md").write_text(f"# API\n\n{LINKED}\n")
    monkeypatch.setattr(skills_tool, "SKILLS_DIR", skills_dir)
    monkeypatch.setattr(skill_commands, "_skill_commands_by_key", {})
    monkeypatch.setattr(skill_bundles, "_bundles_cache", {})
    monkeypatch.setattr(skill_bundles, "_bundles_cache_mtime", None)
    skill_commands.scan_skill_commands()
    return skills_dir


def _view(task_id, **args):
    return json.loads(skills_tool._skill_view_with_bump({"name": "triage", **args}, task_id=task_id))


def test_a_skill_the_run_carries_answers_one_line_and_its_linked_files_still_load(triage_skill):
    job = {"id": "abc123", "prompt": "Triage the queue.", "skills": ["triage"]}
    prompt = _build_job_prompt(job)
    assert BODY in prompt and job[CARRIED_SKILLS_KEY] == ["triage"]

    scope = _CronRunScope(job, "abc123", "run-1")
    scope.enter()
    try:
        repeat = _view(scope.task_id)
        assert repeat["dedup"] is True and repeat["content_returned"] is False and BODY not in json.dumps(repeat)
        assert LINKED in _view(scope.task_id, file_path="references/api.md")["content"]
        assert _view("another-task")["content"].count(BODY) == 1
    finally:
        scope.exit()
    assert scope.task_id not in _skill_view_tracker


def test_a_skill_that_failed_to_load_is_not_marked_as_carried(triage_skill):
    job = {"id": "abc123", "prompt": "Triage.", "skills": ["triage", "missing-skill"]}
    prompt = _build_job_prompt(job)

    assert job[CARRIED_SKILLS_KEY] == ["triage"]
    assert "missing-skill" in prompt.split("Triage.")[0] and BODY in prompt


def _wake(**overrides):
    base = dict(
        load_soul_identity=False, skip_context_files=False, valid_tool_names=["skill_view", "skills_list", "terminal"],
        _task_completion_guidance=False, _tool_use_enforcement=False, _environment_probe=False,
        _kanban_worker_guidance="", _memory_store=None, _memory_manager=None, model="", provider="",
        platform="cron", pass_session_id=False, session_id="", _emit_status=lambda *_a, **_k: None)
    return SimpleNamespace(**{**base, **overrides})


def _built(agent) -> str:
    with (patch("agent.prompt_builder.load_soul_md", return_value=""),
          patch("agent.prompt_builder.build_environment_hints", return_value=""),
          patch("agent.prompt_builder.build_context_files_prompt", return_value=""),
          patch("agent.system_prompt._pb.build_skills_system_prompt", return_value=INDEX)):
        parts = build_system_prompt_parts(agent)
    return "\n\n".join(part for part in parts.values() if part)


def test_a_wake_that_names_its_skills_gets_one_line_instead_of_the_index_and_no_steering_note():
    prompt = _built(_wake(_carried_skills=("triage", "digest")))

    assert "<available_skills>" not in prompt and "Mid-turn user steering" not in prompt
    assert "triage, digest" in prompt and "skills_list" in prompt


def test_a_wake_without_skills_keeps_the_index_but_not_the_steering_note():
    prompt = _built(_wake())

    assert INDEX in prompt and "Mid-turn user steering" not in prompt


def test_an_interactive_session_keeps_the_index_and_the_steering_note():
    prompt = _built(_wake(platform="cli", _carried_skills=("triage",)))

    assert INDEX in prompt and "Mid-turn user steering" in prompt
