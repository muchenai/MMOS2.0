"""One durable previous-month read per person, with bounded recoverable attempts."""

import hashlib
import json
from datetime import timedelta
from uuid import uuid4

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from modules.hr.models import Person

from ..models import PersonalAttendanceMonthlyRequest
from .personal_attendance import (
    BEIJING,
    enabled,
    fetch_attendance_result,
    save_attendance_result,
)


def _configuration_digest():
    return hashlib.sha256(
        json.dumps(
            {
                "source": settings.FEISHU_PERSONAL_ATTENDANCE,
                "app_id": settings.FEISHU_HR_APP_ID,
                "tenants": sorted(settings.FEISHU_ALLOWED_TENANT_KEYS),
            },
            sort_keys=True,
        ).encode()
    ).hexdigest()


def _enqueue(pk):
    from ..tasks import read_monthly_personal_attendance_task

    transaction.on_commit(
        lambda: read_monthly_personal_attendance_task.apply_async(args=[pk], retry=False),
        robust=True,
    )


def schedule_monthly_personal_attendance(*, now=None):
    current = (now or timezone.now()).astimezone(BEIJING)
    if not enabled() or current.day != 3:
        return {"created": 0, "existing": 0}
    month = (current.date().replace(day=1) - timedelta(days=1)).replace(day=1)
    digest = _configuration_digest()
    created = existing = 0
    for person_id in Person.objects.filter(person_type="INTERNAL").values_list("pk", flat=True):
        with transaction.atomic():
            row, new = PersonalAttendanceMonthlyRequest.objects.get_or_create(
                person_id=person_id,
                month=month,
                defaults={
                    "batch_key": f"personal-attendance:{month:%Y-%m}",
                    "configuration_digest": digest,
                    "requested_at": current,
                },
            )
            created += int(new)
            existing += int(not new)
            if row.state == "pending":
                _enqueue(row.pk)
    return {"created": created, "existing": existing}


def _runnable(now):
    return (
        Q(state="pending", next_attempt_at__isnull=True)
        | Q(state="pending", next_attempt_at__lte=now)
        | Q(state="running", lease_until__lte=now)
    )


@transaction.atomic
def _claim(pk):
    row = (
        PersonalAttendanceMonthlyRequest.objects.select_for_update()
        .filter(pk=pk)
        .filter(_runnable(timezone.now()))
        .first()
    )
    if row is None:
        return None
    if row.attempt_count >= 4:
        row.state = "failed"
        row.error_code = "attendance_attempts_exhausted"
        row.save()
        return None
    row.state = "running"
    row.attempt_count += 1
    row.lease_token = uuid4()
    row.lease_until = timezone.now() + timedelta(minutes=3)
    row.save()
    return row


def read_monthly_personal_attendance(pk):
    claimed = _claim(pk)
    if claimed is None:
        return
    error = ""
    result = None
    if not enabled() or _configuration_digest() != claimed.configuration_digest:
        error = "attendance_configuration_changed"
    else:
        result, error = fetch_attendance_result(claimed.person, claimed.month)
    with transaction.atomic():
        row = PersonalAttendanceMonthlyRequest.objects.select_for_update().get(pk=pk)
        if row.lease_token != claimed.lease_token or row.lease_until <= timezone.now():
            return
        if _configuration_digest() != row.configuration_digest:
            result, error = None, "attendance_configuration_changed"
        receipt = save_attendance_result(
            row.person,
            row.month,
            result=result,
            failure_reason=error,
            read_mode="PREVIOUS_MONTH",
            attempted_at=row.requested_at,
            request_key=f"monthly-attendance:{row.pk}:{row.attempt_count}",
        )
        row.result = receipt
        row.error_code = error
        row.state = "succeeded" if not error else "failed" if row.attempt_count >= 4 else "pending"
        row.next_attempt_at = (
            timezone.now() + timedelta(minutes=2 ** (row.attempt_count - 1)) if error else None
        )
        row.completed_at = timezone.now() if not error else None
        row.lease_token = row.lease_until = None
        row.save()


def recover_monthly_personal_attendance():
    ids = list(
        PersonalAttendanceMonthlyRequest.objects.filter(_runnable(timezone.now()))
        .order_by("pk")
        .values_list("pk", flat=True)[:100]
    )
    for pk in ids:
        _enqueue(pk)
    return len(ids)
