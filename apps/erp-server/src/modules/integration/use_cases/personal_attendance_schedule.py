"""Durable monthly previous-month snapshots and daily current-month attendance refreshes."""

import hashlib
import json
from datetime import timedelta
from uuid import uuid4

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from modules.hr.models import Person, PersonnelChange

from ..models import (
    FeishuPersonalAttendanceRead,
    PersonalAttendanceDailyRequest,
    PersonalAttendanceMonthlyRequest,
)
from .personal_attendance import (
    BEIJING,
    enabled,
    fetch_attendance_result,
    save_attendance_result,
)
from .personnel_source import personnel_snapshot_resignation_dates

DAILY_ENQUEUE_BURST = 5
DAILY_ENQUEUE_STEP_SECONDS = 2
DAILY_RECOVERY_BATCH_SIZE = 50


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


def _enqueue(pk, *, countdown=0):
    from ..tasks import read_monthly_personal_attendance_task

    transaction.on_commit(
        lambda: read_monthly_personal_attendance_task.apply_async(
            args=[pk], countdown=countdown, retry=False
        ),
        robust=True,
    )


def _enqueue_daily(pk, *, countdown=0):
    from ..tasks import read_daily_personal_attendance_task

    transaction.on_commit(
        lambda: read_daily_personal_attendance_task.apply_async(
            args=[pk], countdown=countdown, retry=False
        ),
        robust=True,
    )


def _daily_countdown(index: int) -> int:
    return (index // DAILY_ENQUEUE_BURST) * DAILY_ENQUEUE_STEP_SECONDS


def _eligible_person_ids(month, *, include_pending_onboarding=True) -> list[int]:
    """Scope scheduled reads to active internal staff plus staff leaving in target month."""
    active_statuses = [
        Person.EmploymentStatus.EMPLOYED,
        Person.EmploymentStatus.LEAVING,
    ]
    if include_pending_onboarding:
        active_statuses.append(Person.EmploymentStatus.PENDING_ONBOARDING)
    active_ids = set(
        Person.objects.filter(person_type="INTERNAL", status="ACTIVE")
        .filter(Q(employment_status__in=active_statuses) | Q(employment_status__isnull=True))
        .values_list("pk", flat=True)
    )
    left_ids = list(
        Person.objects.filter(
            person_type="INTERNAL",
            employment_status=Person.EmploymentStatus.LEFT,
        ).values_list("pk", flat=True)
    )
    current_month_left_ids: set[int] = set()
    if left_ids:
        leave_dates = {}
        changes = (
            PersonnelChange.objects.filter(
                person_id__in=left_ids,
                change_type="RESIGNATION",
                status__in=["APPLIED", "COMPENSATION_REQUIRED"],
                resignation__last_working_date__isnull=False,
            )
            .order_by("person_id", "-resignation__last_working_date", "-applied_at", "-pk")
            .values_list("person_id", "resignation__last_working_date")
        )
        for person_id, last_working_date in changes:
            leave_dates.setdefault(person_id, last_working_date)
        missing_left_ids = [person_id for person_id in left_ids if person_id not in leave_dates]
        if missing_left_ids:
            for person_id, leave_date in personnel_snapshot_resignation_dates(
                missing_left_ids
            ).items():
                leave_dates.setdefault(person_id, leave_date)
        current_month_left_ids = {
            person_id
            for person_id, leave_date in leave_dates.items()
            if leave_date is not None and leave_date >= month
        }
    return sorted(active_ids | current_month_left_ids)


def _daily_eligible_person_ids(month) -> list[int]:
    return _eligible_person_ids(month, include_pending_onboarding=False)


def schedule_monthly_personal_attendance(*, now=None):
    current = (now or timezone.now()).astimezone(BEIJING)
    if not enabled() or current.day != 3:
        return {"created": 0, "existing": 0}
    month = (current.date().replace(day=1) - timedelta(days=1)).replace(day=1)
    digest = _configuration_digest()
    created = existing = enqueued = 0
    for person_id in _eligible_person_ids(month, include_pending_onboarding=False):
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
            if row.state == "pending" and (
                row.next_attempt_at is None or row.next_attempt_at <= current
            ):
                _enqueue(row.pk, countdown=_daily_countdown(enqueued))
                enqueued += 1
    return {"created": created, "existing": existing}


def schedule_daily_personal_attendance(*, now=None):
    current = (now or timezone.now()).astimezone(BEIJING)
    if not enabled():
        return {"created": 0, "existing": 0}
    run_date = current.date()
    month = run_date.replace(day=1)
    digest = _configuration_digest()
    created = existing = enqueued = 0
    for person_id in _daily_eligible_person_ids(month):
        with transaction.atomic():
            row, new = PersonalAttendanceDailyRequest.objects.get_or_create(
                person_id=person_id,
                run_date=run_date,
                defaults={
                    "month": month,
                    "batch_key": f"personal-attendance-daily:{run_date:%Y-%m-%d}",
                    "configuration_digest": digest,
                    "requested_at": current,
                },
            )
            created += int(new)
            existing += int(not new)
            if row.state == "pending" and (
                row.next_attempt_at is None or row.next_attempt_at <= current
            ):
                _enqueue_daily(row.pk, countdown=_daily_countdown(enqueued))
                enqueued += 1
    return {"created": created, "existing": existing}


def _runnable(now):
    return (
        Q(state="pending", next_attempt_at__isnull=True)
        | Q(state="pending", next_attempt_at__lte=now)
        | Q(state="running", lease_until__lte=now)
    )


@transaction.atomic
def _claim_request(model, pk):
    row = model.objects.select_for_update().filter(pk=pk).filter(_runnable(timezone.now())).first()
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


def _execute_scheduled_read(model, pk, *, read_mode, request_key_prefix):
    claimed = _claim_request(model, pk)
    if claimed is None:
        return
    error = ""
    result = None
    if not enabled() or _configuration_digest() != claimed.configuration_digest:
        error = "attendance_configuration_changed"
    else:
        result, error = fetch_attendance_result(claimed.person, claimed.month)
    with transaction.atomic():
        row = model.objects.select_for_update().get(pk=pk)
        if row.lease_token != claimed.lease_token or row.lease_until <= timezone.now():
            return
        if _configuration_digest() != row.configuration_digest:
            result, error = None, "attendance_configuration_changed"
        receipt = save_attendance_result(
            row.person,
            row.month,
            result=result,
            failure_reason=error,
            read_mode=read_mode,
            attempted_at=row.requested_at,
            request_key=f"{request_key_prefix}:{row.pk}:{row.attempt_count}",
        )
        effective_error = error or (
            receipt.failure_reason
            if receipt.state == FeishuPersonalAttendanceRead.State.FAILED
            else ""
        )
        row.result = receipt
        row.error_code = effective_error
        row.state = (
            "succeeded"
            if not effective_error
            else "failed"
            if row.attempt_count >= 4
            else "pending"
        )
        row.next_attempt_at = (
            timezone.now() + timedelta(minutes=2 ** (row.attempt_count - 1))
            if effective_error
            else None
        )
        row.completed_at = timezone.now() if not effective_error else None
        row.lease_token = row.lease_until = None
        row.save()


def read_monthly_personal_attendance(pk):
    _execute_scheduled_read(
        PersonalAttendanceMonthlyRequest,
        pk,
        read_mode=FeishuPersonalAttendanceRead.ReadMode.PREVIOUS_MONTH,
        request_key_prefix="monthly-attendance",
    )


def read_daily_personal_attendance(pk):
    _execute_scheduled_read(
        PersonalAttendanceDailyRequest,
        pk,
        read_mode=FeishuPersonalAttendanceRead.ReadMode.DAILY_REFRESH,
        request_key_prefix="daily-attendance",
    )


def recover_monthly_personal_attendance():
    ids = list(
        PersonalAttendanceMonthlyRequest.objects.filter(_runnable(timezone.now()))
        .order_by("pk")
        .values_list("pk", flat=True)[:DAILY_RECOVERY_BATCH_SIZE]
    )
    for index, pk in enumerate(ids):
        _enqueue(pk, countdown=_daily_countdown(index))
    return len(ids)


def recover_daily_personal_attendance():
    ids = list(
        PersonalAttendanceDailyRequest.objects.filter(_runnable(timezone.now()))
        .order_by("pk")
        .values_list("pk", flat=True)[:DAILY_RECOVERY_BATCH_SIZE]
    )
    for index, pk in enumerate(ids):
        _enqueue_daily(pk, countdown=_daily_countdown(index))
    return len(ids)
