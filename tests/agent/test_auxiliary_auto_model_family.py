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
