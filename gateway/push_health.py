from __future__ import annotations

from dataclasses import dataclass

from agent.i18n import t
from gateway import device_registry, push_apns
from gateway.device_registry import PushConfigError

CONFIG_RETRY_SECONDS = 60 * 60

_ENVIRONMENT_KEY = "environment_key"
_TOPIC = "topic"
_CREDENTIALS = "credentials"

REASON_KINDS = {
    **dict.fromkeys(("BadEnvironmentKeyInToken", "BadCertificateEnvironment"), _ENVIRONMENT_KEY),
    **dict.fromkeys(("TopicDisallowed", "BadTopic", "MissingTopic"), _TOPIC),
}
OTHER_ENVIRONMENT = {"production": "Sandbox", "sandbox": "Production"}


@dataclass(frozen=True, slots=True)
class Explanation:
    problem: str
    fix: str


def explain(error: PushConfigError) -> Explanation:
    kind = REASON_KINDS.get(error.reason, _CREDENTIALS)
    return Explanation(
        t(f"gateway.push_health.problem_{kind}", other=OTHER_ENVIRONMENT.get(error.environment, "other"),
          reason=error.reason, environment=error.environment.capitalize(), topic=error.topic),
        t(f"gateway.push_health.fix_{kind}"))


def is_held(error: PushConfigError, now: float) -> bool:
    return now - error.last_at < CONFIG_RETRY_SECONDS


def current_config_errors(root) -> list[PushConfigError] | None:
    config = push_apns.load_config(root)
    if config is None:
        return None
    current = config.fingerprint()
    return [error for error in device_registry.push_config_errors(root) if error.fingerprint == current]
