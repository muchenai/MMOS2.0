"""Only attendance modules see a controllable business clock in the owned E2E process."""

import json
import os
import re
from datetime import datetime
from pathlib import Path


def owned_path(environment, filename):
    database = os.environ.get("POSTGRES_DB", "")
    path = Path(os.environ[environment]).resolve()
    if (
        not re.fullmatch(r"erp_e2e_[0-9a-f]{32}", database)
        or path.parent.name != database
        or path.name != filename
    ):
        raise RuntimeError("Attendance E2E requires exact owned fixture")
    return path


class AttendanceClock:
    def __init__(self, original):
        self.original = original

    def __getattr__(self, name):
        return getattr(self.original, name)

    def now(self, *, real_now=None):
        payload = json.loads(
            owned_path(
                "PROJECT_E2E_ATTENDANCE_CLOCK", "attendance-clock.json"
            ).read_text(encoding="utf-8")
        )
        if not payload.get("now"):
            return real_now if real_now is not None else self.original.now()
        value = datetime.fromisoformat(payload["now"])
        if value.tzinfo is None:
            raise RuntimeError("Attendance business clock requires explicit timezone")
        return value


def install():
    import importlib

    from django.utils import timezone

    proxy = AttendanceClock(timezone)
    proxy.now()  # Validate ownership before replacing any module reference.
    # Load the domain's public entry point first, just as the normal API does.
    importlib.import_module("modules.annotation.services")
    # Only override the business-time dependency. Task leases, actual submission
    # timestamps, Django sessions and the public test-clock status use real time.
    for name in (
        "attendance_queries",
        "attendance_month_queries",
        "use_cases.attendance_month_changes",
    ):
        module = importlib.import_module("modules.annotation." + name)
        module.attendance_now = proxy.now
