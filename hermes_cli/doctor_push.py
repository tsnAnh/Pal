from __future__ import annotations

from datetime import datetime

from hermes_cli.doctor_report import Finding, check_fail, check_info, check_ok, doctor_check


@doctor_check("Push notification status", "(could not check: {e})")
def _check_push_delivery(should_fix: bool, f: Finding) -> None:
    from gateway import device_registry, push_apns, push_health
    from hermes_constants import get_hermes_home

    root = device_registry.install_root(get_hermes_home())
    config = push_apns.load_config(root)
    if config is None:
        check_info("APNs push is not configured (optional; set push.apns in config.yaml to alert phones)")
        return
    current = config.fingerprint()
    errors = [error for error in device_registry.push_config_errors(root) if error.fingerprint == current]
    if not errors:
        check_ok("APNs push", "(no rejected configuration recorded)")
        return
    for error in errors:
        explanation = push_health.explain(error)
        since = datetime.fromtimestamp(error.first_at).astimezone().isoformat(timespec="minutes")
        check_fail(explanation.problem, f"({error.reason}, rejected {error.rejections}x since {since})")
        check_info(explanation.fix)
        f.manual_issues.append(f"{explanation.problem} {explanation.fix}")
