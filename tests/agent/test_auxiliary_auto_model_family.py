from __future__ import annotations

import pytest

from agent import auxiliary_client as aux
from utils import base_url_hostname

_KEYS = ("OPENAI_API_KEY", "OPENROUTER_API_KEY", "ANTHROPIC_API_KEY", "DEEPSEEK_API_KEY", "GEMINI_API_KEY",
         "GOOGLE_API_KEY", "OPENAI_BASE_URL")


@pytest.fixture
def home(tmp_path, monkeypatch):
    home = tmp_path / "hermes"
    home.mkdir()
    (home / ".env").write_text("", encoding="utf-8")
    monkeypatch.setenv("HERMES_HOME", str(home))
    for var in _KEYS:
        monkeypatch.delenv(var, raising=False)
    aux._aux_unhealthy_until.clear()
    return home


def _configure(home, aux_model: str, provider: str) -> None:
    (home / "config.yaml").write_text(
        "\n".join([
            "model:",
            '  default: "deepseek-chat"',
            '  provider: "auto"',
            "auxiliary:",
            "  compression:",
            f'    provider: "{provider}"',
            f'    model: "{aux_model}"',
        ]) + "\n",
        encoding="utf-8",
    )


@pytest.mark.parametrize("provider", ["auto", "custom"])
def test_aux_model_goes_to_the_key_whose_vendor_serves_it(home, monkeypatch, provider):
    _configure(home, "deepseek-chat", provider)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-key")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test-key")
    client, model = aux.get_text_auxiliary_client("compression")
    assert model == "deepseek-chat"
    assert base_url_hostname(str(client.base_url)) == "api.deepseek.com"


@pytest.mark.parametrize("provider", ["auto", "custom"])
def test_aux_has_no_client_when_only_another_vendors_key_is_exported(home, monkeypatch, provider):
    _configure(home, "deepseek-chat", provider)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-key")
    assert aux.get_text_auxiliary_client("compression") == (None, None)


def _configure_main(home, main_provider: str, main_model: str, aux_model: str) -> None:
    (home / "config.yaml").write_text(
        "\n".join([
            "model:",
            f'  default: "{main_model}"',
            f'  provider: "{main_provider}"',
            "auxiliary:",
            "  compression:",
            '    provider: "auto"',
            f'    model: "{aux_model}"',
        ]) + "\n",
        encoding="utf-8",
    )


def test_cross_vendor_aux_model_is_not_sent_to_the_single_vendor_main_provider(home, monkeypatch):
    _configure_main(home, "anthropic", "claude-sonnet-4-5", "gpt-5-mini")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-key")
    assert aux.get_text_auxiliary_client("compression") == (None, None)


def test_same_vendor_aux_model_still_rides_the_main_provider(home, monkeypatch):
    _configure_main(home, "anthropic", "claude-sonnet-4-5", "claude-haiku-4-5")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-key")
    client, model = aux.get_text_auxiliary_client("compression")
    assert client is not None
    assert model == "claude-haiku-4-5"


def test_call_llm_route_falls_back_to_the_main_model_when_the_pinned_model_has_no_serving_provider(home, monkeypatch):
    _configure_main(home, "anthropic", "claude-sonnet-4-5", "gpt-5-mini")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-key")
    provider, model, base_url, api_key, api_mode = aux._resolve_task_provider_model("compression")
    route = aux._resolve_call_client(
        "compression", provider=None, model=None, base_url=None, api_key=None, resolved_provider=provider,
        resolved_model=model, resolved_base_url=base_url, resolved_api_key=api_key, resolved_api_mode=api_mode,
        main_runtime=None, async_mode=False)
    assert route.final_model == "claude-sonnet-4-5"


def _configure_fallbacks(home, aux_model: str, fallbacks: list[tuple[str, str]]) -> None:
    entries = [line for provider, model in fallbacks for line in (f'  - provider: "{provider}"', f'    model: "{model}"')]
    (home / "config.yaml").write_text(
        "\n".join([
            "model:", '  default: "deepseek-chat"', '  provider: "deepseek"', "fallback_providers:", *entries,
            "auxiliary:", "  compression:", '    provider: "auto"', f'    model: "{aux_model}"',
        ]) + "\n",
        encoding="utf-8",
    )


def test_pinned_aux_model_skips_a_fallback_rung_of_another_vendor(home, monkeypatch):
    _configure_fallbacks(home, "claude-haiku-4-5", [("gemini", "gemini-2.5-flash")])
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
    assert aux.get_text_auxiliary_client("compression") == (None, None)


def test_pinned_aux_model_lands_on_the_fallback_rung_whose_vendor_serves_it(home, monkeypatch):
    _configure_fallbacks(home, "claude-haiku-4-5", [("gemini", "gemini-2.5-flash"), ("anthropic", "claude-sonnet-4-5")])
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-key")
    client, model = aux.get_text_auxiliary_client("compression")
    assert client is not None
    assert model == "claude-haiku-4-5"
