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

    def now(self):
        payload = json.loads(
            owned_path("PROJECT_E2E_ATTENDANCE_CLOCK", "attendance-clock.json").read_text(
                encoding="utf-8"
            )
        )
        if not payload.get("now"):
            return self.original.now()
        value = datetime.fromisoformat(payload["now"])
        if value.tzinfo is None:
            raise RuntimeError("Attendance business clock requires explicit timezone")
        return value


def install():
    import importlib

    from django.utils import timezone

    proxy = AttendanceClock(timezone)
    proxy.now()  # Validate ownership before replacing any module reference.
    # Load the public service entry point before patching individual use cases.
    importlib.import_module("modules.annotation.services")
    for name in (
        "attendance_queries",
        "attendance_roster",
        "use_cases.monthly_attendance",
        "use_cases.attendance_edits",
        "use_cases.attendance_reviews",
        "use_cases.attendance_batches",
        "use_cases.attendance_batch_read",
    ):
        module = importlib.import_module("modules.annotation." + name)
        module.timezone = proxy
