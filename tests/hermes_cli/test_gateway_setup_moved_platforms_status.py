"""Setup-menu status for the messaging platforms served by bundled plugins.

The old static wizard rows read credentials through ``get_env_value`` (``.env``-backed), so a profile whose
credentials live only in ``.env`` showed "configured". A plain CLI process never loads ``.env`` into
``os.environ``, so a plugin ``is_connected`` that reads only the scoped environment reports "not configured"
for the same profile.
"""

import pytest

# platform -> the credential env vars the old static rows (or config_env enablement) required.
_CREDENTIALS = {
    "telegram": {"TELEGRAM_BOT_TOKEN": "123456:fake-token-abcdef"},
    "discord": {"DISCORD_BOT_TOKEN": "discord-token"},
    "slack": {"SLACK_BOT_TOKEN": "xoxb-1", "SLACK_APP_TOKEN": "xapp-1"},
}


@pytest.mark.parametrize("platform", sorted(_CREDENTIALS))
def test_dotenv_only_credentials_show_configured(monkeypatch, platform):
    import hermes_cli.gateway as gateway_mod

    for creds in _CREDENTIALS.values():
        for name in creds:
            monkeypatch.delenv(name, raising=False)
    row = next(p for p in gateway_mod._all_platforms() if p["key"] == platform)
    assert row.get("_registry_entry") is not None, f"{platform} should come from its bundled plugin"

    monkeypatch.setattr(gateway_mod, "get_env_value", lambda name: None)
    assert gateway_mod._platform_status(row) == "not configured"

    monkeypatch.setattr(gateway_mod, "get_env_value", _CREDENTIALS[platform].get)
    assert gateway_mod._platform_status(row) == "configured"
