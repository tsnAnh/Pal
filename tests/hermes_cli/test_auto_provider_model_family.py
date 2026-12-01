"""``provider: auto`` never lands on a provider that cannot serve the configured model.

Regression: an exported ANTHROPIC_API_KEY took ``model.default: gpt-6.1-sol`` away from the logged-in
openai-codex provider, so every turn 404'd on Anthropic (with the id rewritten to ``gpt-6-1-sol``)
until ``fallback_providers`` kicked in.
"""

from __future__ import annotations

import pytest

from hermes_cli.auth import AuthError, resolve_provider

_OPENROUTER_MIRROR = "https://openrouter.ai/api/v1"


@pytest.fixture
def home(tmp_path, monkeypatch):
    home = tmp_path / "hermes"
    home.mkdir()
    (home / ".env").write_text("", encoding="utf-8")
    monkeypatch.setenv("HERMES_HOME", str(home))
    for var in ("OPENAI_API_KEY", "OPENROUTER_API_KEY", "ANTHROPIC_API_KEY", "HERMES_INFERENCE_PROVIDER"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr("agent.bedrock_adapter.has_aws_credentials", lambda *_a, **_kw: False)
    return home


def _configure(home, model: str, base_url: str = "") -> None:
    lines = ["model:", f'  default: "{model}"', '  provider: "auto"']
    if base_url:
        lines.append(f"  base_url: {base_url}")
    (home / "config.yaml").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _login(monkeypatch, provider_id: str) -> None:
    monkeypatch.setattr("hermes_cli.auth._load_auth_store", lambda: {"active_provider": provider_id})
    monkeypatch.setattr("hermes_cli.auth.get_auth_status", lambda p=None: {"logged_in": p == provider_id})


@pytest.mark.parametrize(
    ("model", "base_url", "env", "login", "expected"),
    [
        pytest.param("gpt-6.1-sol", _OPENROUTER_MIRROR, {"ANTHROPIC_API_KEY": "sk-ant-test-key"}, "openai-codex",
                     "openai-codex", id="gpt-model-skips-anthropic-key-for-codex-login"),
        pytest.param("claude-sonnet-4.6", "", {"ANTHROPIC_API_KEY": "sk-ant-test-key"}, "openai-codex",
                     "anthropic", id="claude-model-still-uses-anthropic-key"),
        pytest.param("my-model", "https://api.deepseek.com/v1",
                     {"ANTHROPIC_API_KEY": "sk-ant-test-key", "DEEPSEEK_API_KEY": "sk-test-key"}, None,
                     "deepseek", id="base-url-owner-breaks-the-tie"),
    ],
)
def test_auto_picks_a_provider_that_serves_the_model(home, monkeypatch, model, base_url, env, login, expected):
    _configure(home, model, base_url)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    if login:
        _login(monkeypatch, login)
    assert resolve_provider("auto") == expected


def test_auto_fails_at_resolution_when_no_credentialed_provider_serves_the_model(home, monkeypatch):
    from hermes_cli.runtime_provider import resolve_runtime_provider

    _configure(home, "gpt-6.1-sol", _OPENROUTER_MIRROR)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-key")
    with pytest.raises(AuthError) as excinfo:
        resolve_runtime_provider(requested="auto")
    assert excinfo.value.code == "model_provider_mismatch"
    assert "gpt-6.1-sol" in str(excinfo.value)
    assert "anthropic" in str(excinfo.value)


@pytest.mark.parametrize(
    ("base_url", "login"),
    [
        pytest.param("https://api.openai.com/v1", "openai-api", id="openai-api-host"),
        pytest.param("https://chatgpt.com/backend-api/codex", "openai-codex", id="codex-host"),
    ],
)
def test_first_party_base_url_owner_breaks_the_tie(home, monkeypatch, base_url, login):
    _configure(home, "my-model", base_url)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test-key")
    _login(monkeypatch, login)
    assert resolve_provider("auto") == login
