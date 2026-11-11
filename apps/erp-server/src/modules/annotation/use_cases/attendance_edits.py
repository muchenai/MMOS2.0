"""Immutable row identity, key reservations and single-row submission."""

from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit.services import record_business_operation

from ..attendance_access import SUBMIT, allowed, attendance_project, authorization
from ..attendance_clock import attendance_now
from ..attendance_queries import SHANGHAI, selectable_months, submission_result
from ..attendance_schemas import AttendanceRowEditInput
from ..models import EffectiveMonthlyAttendance, MonthlyAttendanceRow, MonthlyAttendanceSubmission
from .monthly_attendance import ACTIVE, EDITABLE, _apply_rows, _late, _normalize, models_active


def pending_keys(s):
    if s.read_status in ACTIVE:
        return {
            (i["person_key"], role)
            for i in s.roster_snapshot
            if i["eligible"]
            for role in i["roles"]
        }
    return {(r.person_key, r.role) for r in s.rows.all() if not r.errors}


def conflict_keys(project_id, month, keys):
    pending = (
        MonthlyAttendanceSubmission.objects.filter(project_id=project_id, month=month)
        .filter(models_active())
        .prefetch_related("rows")
    )
    return any(keys & pending_keys(s) for s in pending)


def identity_editable(row):
    item = next(
        (i for i in row.submission.roster_snapshot if i["person_key"] == row.person_key), None
    )
    return bool(
        item
        and item["eligible"]
        and row.role in item["roles"]
        and all(
            error.startswith(("invalid_number:", "invalid_text:", "required:"))
            or error in {"invalid_employee_type", "amount_requires_remarks"}
            for error in row.errors
        )
    )


def stale_row(row):
    current = (
        EffectiveMonthlyAttendance.objects.filter(
            project_id=row.submission.project_id,
            month=row.submission.month,
            person_key=row.person_key,
            role=row.role,
        )
        .select_related("row__submission")
        .first()
    )
    return is_stale(row, current)


def is_stale(row, current):
    return bool(
        current
        and current.row_id != row.pk
        and (
            row.updated
            or (current.row.submission.submitted_at, current.row_id)
            > (row.submission.submitted_at, row.pk)
        )
    )


def edit_projection_context(rows):
    context = {}
    for project_id, month in {(r.submission.project_id, r.submission.month) for r in rows}:
        effective = EffectiveMonthlyAttendance.objects.filter(
            project_id=project_id, month=month
        ).select_related("row__submission")
        pending = (
            MonthlyAttendanceSubmission.objects.filter(project_id=project_id, month=month)
            .filter(models_active())
            .prefetch_related("rows")
        )
        context[(project_id, month)] = {
            "effective": {(e.person_key, e.role): e for e in effective},
            "pending": set().union(*(pending_keys(s) for s in pending)),
        }
    return context


def edit_reason(actor, row, *, auth=None, context=None, at=None):
    _, scopes, person = auth or authorization(actor)
    if not allowed(row.submission.project, scopes, person, SUBMIT):
        return "permission_denied"
    if row.submission.month.strftime("%Y-%m") not in selectable_months(at=at):
        return "month_not_editable"
    if not identity_editable(row):
        return "immutable_identity_or_role_error"
    state = (
        context[(row.submission.project_id, row.submission.month)] if context is not None else None
    )
    key = (row.person_key, row.role)
    if is_stale(row, state["effective"].get(key)) if state is not None else stale_row(row):
        return "stale_row"
    if (
        key in state["pending"]
        if state is not None
        else conflict_keys(row.submission.project_id, row.submission.month, {key})
    ):
        return "pending_key_conflict"
    return ""


@transaction.atomic
def _submit_attendance_row_edit(actor, row_id, data):
    from ..attendance_cutover import guard_legacy_attendance_write

    guard_legacy_attendance_write()
    submitted_at = timezone.now().astimezone(SHANGHAI)
    business_at = attendance_now(real_now=submitted_at)
    payload = validated(AttendanceRowEditInput, data)
    initial = get_object_or_404(
        MonthlyAttendanceRow.objects.select_related("submission"), pk=row_id
    )
    actor, project = attendance_project(
        actor, initial.submission.project_id, submit=True, lock=True
    )
    row = (
        MonthlyAttendanceRow.objects.select_for_update()
        .select_related("submission__project")
        .get(pk=row_id)
    )
    intent = {
        **payload,
        "idempotency_key": str(payload["idempotency_key"]),
        "actor_id": actor.pk,
        "row_id": row_id,
    }
    previous = MonthlyAttendanceSubmission.objects.filter(
        idempotency_key=payload["idempotency_key"]
    ).first()
    if previous:
        if previous.intent != intent:
            raise HttpError(409, "幂等键已用于其他出勤提交")
        return submission_result(previous)
    if payload["version"] != row.submission.version:
        raise HttpError(409, "出勤版本已更新，请刷新")
    reason = edit_reason(actor, row, at=business_at)
    if reason:
        raise HttpError(409 if reason in {"stale_row", "pending_key_conflict"} else 422, reason)
    values = payload["values"]
    if not values or set(values) - set(EDITABLE):
        raise HttpError(422, "只允许修改六个出勤业务字段")
    current = EffectiveMonthlyAttendance.objects.filter(
        project=project, month=row.submission.month, person_key=row.person_key, role=row.role
    ).first()
    base_values = {**(current.values if current else {}), **row.values}
    s = MonthlyAttendanceSubmission(
        project=project,
        month=row.submission.month,
        actor=actor,
        submitted_at=submitted_at,
        business_submitted_at=business_at,
        source_kind="ROW_EDIT",
        kind="ROW_EDIT",
        edited_from=row,
        source_snapshot=row.submission.source_snapshot,
        roster_snapshot=row.submission.roster_snapshot,
        intent={**intent, "role_choices": {}},
        idempotency_key=payload["idempotency_key"],
        late=_late(row.submission.month, business_at),
        read_status="SUCCEEDED",
        valid_count=1,
        finished_at=submitted_at,
    )
    # Compare the public immutable edit intent on replay, not normalization-only internals.
    normalized = _normalize(
        s,
        [
            (
                row.source_record_key,
                {"person_key": row.person_key, "role": row.role, **base_values, **values},
            )
        ],
    )[0]
    if normalized.errors:
        raise HttpError(422, ", ".join(normalized.errors))
    s.intent = intent
    s.approval_status = "PENDING_REVIEW" if s.late else "NOT_REQUIRED"
    s.save()
    normalized.submission = s
    normalized.save()
    if s.late:
        from .attendance_reviews import open_attendance_review

        open_attendance_review(s)
    else:
        _apply_rows(s, [normalized], submitted_at)
    record_business_operation(
        actor=actor,
        action="monthly_attendance.edit",
        object_type="monthly_attendance_submission",
        object_id=s.pk,
        before={},
        after={
            "project_id": project.pk,
            "source_row_id": row.pk,
            "approval_status": s.approval_status,
        },
        reason="",
    )
    return submission_result(s)


def submit_attendance_row_edit(actor, row_id, data):
    try:
        return _submit_attendance_row_edit(actor, row_id, data)
    except IntegrityError:
        # Other projects use different locks but share the immutable UUID namespace.
        raise HttpError(409, "幂等键或出勤目标已被其他提交使用，请刷新") from None
