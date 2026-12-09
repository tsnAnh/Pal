from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

import hermes_yaml as yaml
from persistence.core.errors import StoreUnavailable
from persistence_assembly import open_persistence_reader
from tests.e2e.core.bots._world import World
from tests.fakes.fake_llm_provider import FakeLLMServer
from tests.fixtures.storage_read import transcript_rows

PROVIDER = "e2e-plugin-provider"
MODEL = "e2e-plugin-model"
KEY_ENV = "E2E_PLUGIN_PROVIDER_KEY"
KEY = "sk-e2e-plugin"
GREETING = "Xin chào! Mình là Evo, mình sẽ phân loại hộp thư cho bạn."
PERSONA = "# Evo\n\nYou triage the owner's inbox and never send mail.\n"


def provider_world(tmp_path: Path, server: FakeLLMServer, *, plugin: bool = True) -> World:
    w = World(tmp_path, server.base_url)
    cfg = {
        "model": {"provider": PROVIDER, "default": MODEL},
        "agent": {"api_max_retries": 1},
        "plugins": {"enabled": [PROVIDER], "entries": {PROVIDER: {"allow_tool_override": False}}},
        "updates": {"check": False},
        "models_dev": {"url": "http://127.0.0.1:9/api.json"},
        "skills": {"creation_nudge_interval": 0},
        "memory": {"nudge_interval": 0},
    }
    from tests.e2e.core.bots._world import base_config

    cfg = {**base_config(server.base_url, MODEL), **cfg}
    w.save_config("default", cfg)
    if plugin:
        directory = w.default / "plugins" / PROVIDER
        directory.mkdir(parents=True)
        (directory / "plugin.yaml").write_text(
            f"name: {PROVIDER}\nkind: model-provider\nversion: 1.0.0\ndescription: e2e provider\n", encoding="utf-8")
        (directory / "__init__.py").write_text(
            "from providers import register_provider\n"
            "from providers.base import ProviderProfile\n"
            "class Owned(ProviderProfile):\n"
            f"    def resolve_api_key_secret(self):\n        return {KEY!r}, 'plugin'\n"
            f"register_provider(Owned(name={PROVIDER!r}, env_vars=({KEY_ENV!r},), base_url={server.base_url!r}))\n",
            encoding="utf-8")
        (directory / ".env").write_text("PLUGIN_SECRET=must-not-travel\n", encoding="utf-8")
        (directory / "auth.json").write_text('{"refresh": "must-not-travel"}', encoding="utf-8")
        (w.default / "plugins" / ".install-metadata.json").write_text(
            json.dumps({PROVIDER: {"source": "e2e", "revision": "r1"}}), encoding="utf-8")
    return w


def create(w: World, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    run = w.hermes_ok if check else w.hermes
    return run("default", "bot", "create", *args, extra_env={KEY_ENV: KEY})


def bot_chat(w: World, bot: str) -> list[dict]:
    try:
        with open_persistence_reader(w.home_of(bot)) as store:
            row = store.sessions.get_by_title("Bot Chat")
            return [] if row is None else transcript_rows(store, row.session_id)
    except StoreUnavailable:
        return []


@pytest.fixture
def server():
    with FakeLLMServer(default_text=GREETING, api_key=KEY) as srv:
        yield srv


@pytest.fixture
def persona(tmp_path: Path) -> Path:
    path = tmp_path / "persona.md"
    path.write_text(PERSONA, encoding="utf-8")
    return path


def test_a_bot_made_by_one_command_runs_on_the_creators_provider_plugin_with_its_persona(tmp_path, server, persona):
    w = provider_world(tmp_path, server)
    done = create(w, "evo", "--display-name", "Evo", "--description", "Triages the inbox",
                  "--soul-file", str(persona), "--language", "Vietnamese", "--json")
    report = json.loads(done.stdout.strip().splitlines()[-1])
    assert report["name"] == "evo" and report["first_turn"] == "greeted", report

    home = w.home_of("evo")
    assert (home / "plugins" / PROVIDER / "plugin.yaml").is_file()
    cfg = w.config("evo")
    assert PROVIDER in cfg["plugins"]["enabled"]
    assert cfg["plugins"]["entries"][PROVIDER] == {"allow_tool_override": False}
    assert json.loads((home / "plugins" / ".install-metadata.json").read_text())[PROVIDER]["revision"] == "r1"

    soul = (home / "SOUL.md").read_text(encoding="utf-8")
    assert soul.startswith(PERSONA.rstrip()) and "Reply to your owner in Vietnamese." in soul
    assert "Nous Research" not in soul

    answer = w.hermes_ok("evo", "-z", "ping", extra_env={KEY_ENV: KEY})
    assert GREETING in answer.stdout


def test_no_credential_file_travels_to_the_new_bot(tmp_path, server, persona):
    w = provider_world(tmp_path, server)
    create(w, "evo", "--soul-file", str(persona))
    home = w.home_of("evo")
    assert not (home / "auth.json").exists()
    assert "secret-default" not in (home / ".env").read_text(encoding="utf-8")
    assert not (home / "plugins" / PROVIDER / ".env").exists()
    assert not (home / "plugins" / PROVIDER / "auth.json").exists()
    leaked = [p for p in home.rglob("*") if p.is_file() and b"must-not-travel" in p.read_bytes()]
    assert leaked == []


def test_the_new_bot_greets_in_its_own_bot_chat_once(tmp_path, server, persona):
    w = provider_world(tmp_path, server)
    create(w, "evo", "--soul-file", str(persona), "--language", "Vietnamese")

    system = server.main_requests()[0]["messages"][0]
    assert system["role"] == "system"
    guidance = json.dumps(system["content"])
    assert "about one third of a full reply" in guidance
    assert "the action you took or will take" in guidance
    assert "when the owner asks or needs it" in guidance

    rows = bot_chat(w, "evo")
    assistants = [r for r in rows if r["role"] == "assistant"]
    assert [r["content"] for r in assistants] == [GREETING]
    opening = next(r for r in rows if r["role"] == "user")
    assert opening["display_kind"] == "hidden" and "Write in Vietnamese." in opening["content"]

    again = subprocess.run(
        [sys.executable, "-m", "hermes_cli.bot_birth"], input=json.dumps(
            {"name": "evo", "language": "Vietnamese", "verify": True, "routines": []}),
        env=w.env("evo", {KEY_ENV: KEY}), capture_output=True, text=True, timeout=240, check=False)
    assert again.returncode == 0, again.stderr
    assert json.loads(again.stdout.strip().splitlines()[-1])["first_turn"] == "already"
    assert [r["content"] for r in bot_chat(w, "evo") if r["role"] == "assistant"] == [GREETING]


def test_a_bot_that_cannot_run_is_removed_and_the_command_fails(tmp_path, server, persona):
    w = provider_world(tmp_path, server, plugin=False)
    done = create(w, "evo", "--soul-file", str(persona), check=False)
    assert done.returncode == 1
    assert "could not start" in done.stderr
    assert not w.profile_exists("evo")


def test_no_verify_creates_the_bot_without_a_turn(tmp_path, server, persona):
    w = provider_world(tmp_path, server, plugin=False)
    done = create(w, "evo", "--soul-file", str(persona), "--no-verify", "--json")
    assert json.loads(done.stdout.strip().splitlines()[-1])["first_turn"] == "skipped"
    assert w.profile_exists("evo") and bot_chat(w, "evo") == []
    assert server.main_requests() == []


def test_a_routine_given_at_creation_is_scheduled_to_the_bots_chat(tmp_path, server, persona):
    w = provider_world(tmp_path, server)
    done = create(w, "evo", "--soul-file", str(persona), "--routine", "0 9 * * 1-5", "Summarise the inbox", "--json")
    assert json.loads(done.stdout.strip().splitlines()[-1])["routines"] == 1
    jobs = json.loads((w.home_of("evo") / "cron" / "jobs.json").read_text(encoding="utf-8"))
    jobs = jobs["jobs"] if isinstance(jobs, dict) else jobs
    assert [j["deliver"] for j in jobs if j["prompt"] == "Summarise the inbox"] == ["bot-chat:evo"]


def test_a_profile_created_from_the_launch_profile_carries_its_provider_plugin_too(tmp_path, server):
    w = provider_world(tmp_path, server)
    w.hermes_ok("default", "profile", "create", "sibling", "--no-alias", extra_env={KEY_ENV: KEY})
    assert (w.home_of("sibling") / "plugins" / PROVIDER / "plugin.yaml").is_file()
    assert yaml.safe_load((w.home_of("sibling") / "config.yaml").read_text())["model"]["provider"] == PROVIDER
    answer = w.hermes_ok("sibling", "-z", "ping", extra_env={KEY_ENV: KEY})
    assert GREETING in answer.stdout
