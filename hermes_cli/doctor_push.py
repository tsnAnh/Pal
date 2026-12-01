from __future__ import annotations

from hermes_cli.doctor_report import Finding, check_fail, check_info, check_ok, doctor_check
from hermes_cli.push_routes import held_routes


@doctor_check("Push notification status", "(could not check: {e})")
def _check_push_delivery(should_fix: bool, f: Finding) -> None:
    routes = held_routes()
    if routes is None:
        check_info("APNs push is not configured (optional; set push.apns in config.yaml to alert phones)")
        return
    if not routes:
        check_ok("APNs push", "(no rejected configuration recorded)")
        return
    for route in routes:
        check_fail(route.problem, f"({route.reason}, rejected {route.rejections}x since {route.since})")
        check_info(route.fix)
        f.manual_issues.append(f"{route.problem} {route.fix}")
