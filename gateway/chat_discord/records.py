from __future__ import annotations

from pathlib import Path
from typing import Any

from gateway.chat_slack.records import SlackRecords
from hermes_constants import get_default_hermes_root


class DiscordRecords(SlackRecords):
    def __init__(self, path: Path | None = None):
        super().__init__(path or get_default_hermes_root() / "chat_discord" / "records.json")

    def apps(self) -> list[dict[str, Any]]:
        with self._lock:
            return [{**record, "bot": key.split("|", 1)[0]} for key, record in self._read()["apps"].items()]

    def set_space_webhook(self, bot: str, workspace: str, channel_id: str, webhook: dict[str, str] | None) -> None:
        with self.edit() as data:
            spaces = data["apps"].setdefault(f"{bot}|{workspace}", {"workspace": workspace}).setdefault("space_webhooks", {})
            if webhook is None:
                spaces.pop(channel_id, None)
            else:
                spaces[channel_id] = webhook
