from __future__ import annotations

import hermes_yaml as yaml

from agent import i18n
from hermes_constants import get_hermes_home


def write_overlay(lang: str, messages: dict[str, str]) -> None:
    directory = get_hermes_home() / "locales"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{lang}.yaml").write_text(yaml.safe_dump(messages, allow_unicode=True), encoding="utf-8")
    i18n.reset_language_cache()
