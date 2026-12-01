from __future__ import annotations

from dataclasses import dataclass

from gateway.device_registry import PushConfigError

CONFIG_RETRY_SECONDS = 60 * 60

_ENVIRONMENT_KEY = ("APNs key is {other}-only; {environment} devices can't receive push.",
                    "Create an APNs key with Sandbox & Production access in the Apple Developer portal, point "
                    "APNS_AUTH_KEY_PATH at it and set push.apns.key_id to match.")
_TOPIC = ("APNs key may not push to topic {topic}; {environment} devices can't receive push.",
          "Edit the key in the Apple Developer portal to include that topic, or set push.apns.topic in config.yaml "
          "to a topic the key allows.")
_CREDENTIALS = ("APNs rejected the key ({reason}); no device can receive push.",
                "Check that push.apns.key_id and push.apns.team_id in config.yaml match the .p8 key named by "
                "APNS_AUTH_KEY_PATH and that the key is still active.")

EXPLANATIONS = {
    **dict.fromkeys(("BadEnvironmentKeyInToken", "BadCertificateEnvironment"), _ENVIRONMENT_KEY),
    **dict.fromkeys(("TopicDisallowed", "BadTopic", "MissingTopic"), _TOPIC),
}
OTHER_ENVIRONMENT = {"production": "Sandbox", "sandbox": "Production"}


@dataclass(frozen=True, slots=True)
class Explanation:
    problem: str
    fix: str


def explain(error: PushConfigError) -> Explanation:
    problem, fix = EXPLANATIONS.get(error.reason, _CREDENTIALS)
    return Explanation(
        problem.format(other=OTHER_ENVIRONMENT.get(error.environment, "other"), reason=error.reason,
                       environment=error.environment.capitalize(), topic=error.topic), fix)


def is_held(error: PushConfigError, now: float) -> bool:
    return now - error.last_at < CONFIG_RETRY_SECONDS
