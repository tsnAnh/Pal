from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime

from gateway import device_registry, push_health
from hermes_constants import get_hermes_home


@dataclass(frozen=True, slots=True)
class HeldRoute:
    environment: str
    topic: str
    reason: str
    since: str
    rejections: int
    problem: str
    fix: str

    def as_dict(self) -> dict:
        return asdict(self)


def held_routes() -> list[HeldRoute] | None:
    errors = push_health.current_config_errors(device_registry.install_root(get_hermes_home()))
    if errors is None:
        return None
    routes = []
    for error in errors:
        explanation = push_health.explain(error)
        since = datetime.fromtimestamp(error.first_at).astimezone().isoformat(timespec="minutes")
        routes.append(HeldRoute(error.environment, error.topic, error.reason, since, error.rejections,
                                explanation.problem, explanation.fix))
    return routes
