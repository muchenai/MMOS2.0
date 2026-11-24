"""Monthly submission intent, isolated candidates and transactional effective facts."""

from collections import Counter
from collections.abc import Mapping
from dataclasses import asdict
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from uuid import uuid4

from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit.services import record_business_operation
from modules.integration import services as integration

from ..attendance_access import attendance_project
from ..attendance_clock import attendance_now
from ..attendance_queries import SHANGHAI, month_date, submission_result
from ..attendance_roster import current_owner_names, roster_snapshot
from ..attendance_schemas import AttendanceInput
from ..models import (
    EffectiveMonthlyAttendance,
    MonthlyAttendanceRow,
    MonthlyAttendanceSubmission,
    Project,
)

ACTIVE = ("QUEUED", "RUNNING")
MAX_ATTEMPTS = 3
FIELDS = dict(
    zip(
        integration.ATTENDANCE_COLUMNS,
        (
            "employee_no",
            "name",
            "employee_type",
            "wage_days",
            "attendance_days",
            "performance_amount",
            "project_manager",
            "project_code",
            "project_name",
            "extra_amount",
            "remarks",
        ),
        strict=True,
    )
)
NUMBERS = ("wage_days", "attendance_days", "performance_amount", "extra_amount")
EDITABLE = ("employee_type", *NUMBERS, "remarks")


def _late(month, submitted_at):
    next_month = (
        month.replace(year=month.year + 1, month=1)
        if month.month == 12
        else month.replace(month=month.month + 1)
    )
    return submitted_at >= datetime(next_month.year, next_month.month, 4, tzinfo=SHANGHAI)


def _text_value(value):
    """Only scalar values or proved plain-text segments; never person/control labels."""
    if isinstance(value, str):
        return value.strip()
    if type(value) in (int, float):
        return str(value)
    if (
        isinstance(value, (list, tuple))
        and value
        and all(
            isinstance(segment, Mapping)
            and set(segment) <= {"text", "type"}
            and isinstance(segment.get("text"), str)
            and segment.get("type", "text") == "text"
            for segment in value
        )
    ):
        return "".join(segment["text"] for segment in value).strip()
    return None


def _identity(values, roster):
    raw_number = values.get("employee_no")
    number = _text_value(raw_number)
    if raw_number not in (None, "") and number is None:
        return None
    key = _text_value(values.get("person_key"))
    if number:
        matches = [item for item in roster if item["employee_no"] == number]
    elif key:
        matches = [item for item in roster if item["person_key"] == key]
    else:
        name = _text_value(values.get("name"))
        matches = [
            item
            for item in roster
            if item["person_key"].startswith("external:") and item["name"] == name
        ]
    return matches[0] if len(matches) == 1 else None


def submit_monthly_attendance(actor, data):
    from ..attendance_cutover import guard_legacy_attendance_write

    guard_legacy_attendance_write()
    submitted_at = timezone.now().astimezone(SHANGHAI)
    business_at = attendance_now(real_now=submitted_at).astimezone(SHANGHAI)
    payload = validated(AttendanceInput, data)
    actor, project = attendance_project(actor, payload["project_id"], submit=True)
    month = month_date(payload["month"])
    source_url = payload["source_url"]
    if bool(source_url) == (payload["rows"] is not None):
        raise HttpError(422, "请提供在线来源或全员填补行")
    intent = {**payload, "idempotency_key": str(payload["idempotency_key"]), "actor_id": actor.pk}
    previous = MonthlyAttendanceSubmission.objects.filter(
        idempotency_key=payload["idempotency_key"]
    ).first()
    if previous:
        if previous.intent != intent:
            raise HttpError(409, "幂等键已用于其他出勤提交")
        return submission_result(previous)
    # Month validation uses click time, before network I/O.
    current = business_at.date().replace(day=1)
    previous_month = (
        current.replace(year=current.year - 1, month=12)
        if current.month == 1
        else current.replace(month=current.month - 1)
    )
    if month not in (current, previous_month):
        raise HttpError(422, "只能提交当前月或上个月")
    source = {"project_code": project.project_code, "project_name": project.project_name}
    if source_url:
        try:
            locator = integration.resolve_project_table_source(source_url)
        except integration.ProjectTableSourceError:
            raise HttpError(422, "在线表来源无法唯一定位") from None
        source.update(url=source_url, locator=asdict(locator))
    try:
        with transaction.atomic():
            actor, project = attendance_project(actor, project.pk, submit=True, lock=True)
            previous = MonthlyAttendanceSubmission.objects.filter(
                idempotency_key=payload["idempotency_key"]
            ).first()
            if previous:
                if previous.intent != intent:
                    raise HttpError(409, "幂等键已用于其他出勤提交")
                return submission_result(previous)
            roster = roster_snapshot(project, business_at, month)
            from .attendance_edits import conflict_keys

            keys = {(i["person_key"], role) for i in roster if i["eligible"] for role in i["roles"]}
            if MonthlyAttendanceSubmission.objects.filter(
                project=project, month=month, kind="WHOLE"
            ).filter(models_active()).exists() or conflict_keys(project.pk, month, keys):
                raise HttpError(409, "本项目统计月有重叠的待读取或待审批提交")
            source.update(current_owner_names(project))
            if payload["rows"] is not None:
                actual = {
                    item["person_key"]
                    for row in payload["rows"]
                    if (item := _identity(row, roster))
                }
                expected = {item["person_key"] for item in roster if item["eligible"]}
                if not expected or not expected.issubset(actual):
                    raise HttpError(422, "全员填补必须包含完整的可提报人员清单")
            late = _late(month, business_at)
            s = MonthlyAttendanceSubmission.objects.create(
                project=project,
                month=month,
                actor=actor,
                submitted_at=submitted_at,
                business_submitted_at=business_at,
                source_kind="ONLINE" if source_url else "ROSTER",
                source_snapshot=source,
                roster_snapshot=roster,
                intent=intent,
                idempotency_key=payload["idempotency_key"],
                late=late,
                approval_status="PENDING_REVIEW" if late else "NOT_REQUIRED",
            )
            record_business_operation(
                actor=actor,
                action="monthly_attendance.submit",
                object_type="monthly_attendance_submission",
                object_id=s.pk,
                before={},
                after=dict(
                    project_id=project.pk,
                    month=payload["month"],
                    read_status=s.read_status,
                    approval_status=s.approval_status,
                ),
                reason="",
            )
            if source_url:
                dispatch_token = _reserve_dispatch(s, timezone.now())
                transaction.on_commit(lambda: enqueue_monthly_attendance(s.pk, dispatch_token))
    except IntegrityError:
        previous = MonthlyAttendanceSubmission.objects.filter(
            idempotency_key=payload["idempotency_key"]
        ).first()
        if previous and previous.intent == intent:
            return submission_result(previous)
        raise HttpError(409, "同项目统计月或幂等键提交冲突") from None
    if not source_url:
        return read_monthly_attendance(s.pk)
    return submission_result(s)


def models_active():
    from django.db.models import Q

    return Q(read_status__in=ACTIVE) | Q(approval_status="PENDING_REVIEW")


def _number(value):
    if isinstance(value, (tuple, list)):
        value = _text_value(value)
        if value is None:
            raise ValueError
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError
    try:
        text = str(value)
        if len(text) > 256:
            raise ValueError
        number = Decimal(text)
        if (
            not number.is_finite()
            or len(number.as_tuple().digits) > 256
            or abs(number.as_tuple().exponent) > 256
        ):
            raise ValueError
        return format(number, "f")
    except (InvalidOperation, TypeError):
        raise ValueError from None


def _raw_value(value):
    if isinstance(value, Mapping):
        return {str(k): _raw_value(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [_raw_value(v) for v in value]
    if value is None or isinstance(value, (str, bool, int)):
        return value
    return str(value)


def _normalize(s, raw_rows, *, accepted_project_names=()):
    identified = [_identity(values, s.roster_snapshot) for _, values in raw_rows]
    counts = Counter(item["person_key"] for item in identified if item)
    rows = []
    for ordinal, ((record_key, raw), item) in enumerate(
        zip(raw_rows, identified, strict=True), start=1
    ):
        errors = []
        values = {}
        if item and counts[item["person_key"]] > 1:
            errors = ["duplicate_employee"]
        elif item is None:
            errors = ["unidentified_person"]
        elif not item["eligible"]:
            errors = [item["reason"]]
        role = str(
            raw.get("role")
            or s.intent["role_choices"].get(item["person_key"] if item else "", "")
            or s.intent["role_choices"].get(item["employee_no"] if item else "", "")
        ).strip()
        if item and not errors:
            if not role and len(item["roles"]) == 1:
                role = item["roles"][0]
            if role not in item["roles"]:
                errors.append("explicit_project_role_required")
            for field in ("project_code", "project_name"):
                if (
                    field == "project_name"
                    and _text_value(raw.get(field)) in accepted_project_names
                ):
                    continue
                if field in raw and _text_value(raw[field]) != s.source_snapshot[field]:
                    errors.append("project_mismatch:" + field)
            if s.source_kind == "ROSTER" and set(raw) - {
                "employee_no",
                "person_key",
                "role",
                *EDITABLE,
            }:
                errors.append("immutable_or_unknown_field")
            for field in EDITABLE:
                if field not in raw:
                    continue
                value = raw[field]
                if field in NUMBERS:
                    try:
                        value = _number(value)
                        if field in ("wage_days", "attendance_days") and value is None:
                            errors.append("required:" + field)
                        elif field in ("wage_days", "attendance_days") and Decimal(value) < 0:
                            errors.append("invalid_number:" + field)
                    except ValueError:
                        errors.append("invalid_number:" + field)
                        value = None
                else:
                    scalar = _text_value(value)
                    if value is not None and scalar is None:
                        errors.append("invalid_text:" + field)
                    value = scalar
                    if value is not None and len(value) > 4000:
                        errors.append("invalid_text:" + field)
                    if field == "employee_type" and value not in ("线上", "线下"):
                        errors.append("invalid_employee_type")
                values[field] = value
            # Edits already supply their fully merged values. Whole candidates stay sparse
            # and need the current effective values under the project lock below.
            if s.kind == "ROW_EDIT" and _amount_requires_remarks(values):
                errors.append("amount_requires_remarks")
        rows.append(
            MonthlyAttendanceRow(
                submission=s,
                ordinal=ordinal,
                source_record_key=record_key,
                person_key=item["person_key"] if item else "",
                employee_no=item["employee_no"] if item else str(raw.get("employee_no") or "")[:64],
                name=item["name"] if item else str(raw.get("name") or "")[:128],
                role=role[:32],
                raw_values=_raw_value(raw),
                values=values,
                errors=errors,
            )
        )
    return rows


def prepare_frozen_attendance(s, raw_rows, *, accepted_project_names=(), lock_effective=False):
    """Same-module batch entry: preserve normalization and retained-value invariants."""
    rows = _normalize(s, raw_rows, accepted_project_names=accepted_project_names)
    _validate_retained_rows(s, rows, lock=lock_effective)
    return rows


def complete_frozen_attendance(s, rows, *, present_keys=None, preserve_person_keys=None):
    """Finalize already validated ONLINE candidates under the caller's project lock."""
    s.save()
    for row in rows:
        row.submission = s
    MonthlyAttendanceRow.objects.bulk_create(rows)
    s.valid_count = len(rows)
    s.read_status = "SUCCEEDED"
    s.finished_at = s.submitted_at
    s.save()
    if s.late:
        from .attendance_reviews import open_attendance_review

        open_attendance_review(s)
    else:
        _apply_rows(
            s,
            rows,
            s.submitted_at,
            replace_missing=(s.source_kind == "ONLINE" and s.kind == "WHOLE" and not s.error_count),
            present_keys=present_keys,
            preserve_person_keys=preserve_person_keys,
        )
    record_business_operation(
        actor=s.actor,
        action="monthly_attendance.submit",
        object_type="monthly_attendance_submission",
        object_id=s.pk,
        before={},
        after=dict(
            project_id=s.project_id,
            month=s.month.strftime("%Y-%m"),
            read_status=s.read_status,
            approval_status=s.approval_status,
            batch_id=s.batch_id,
        ),
        reason="",
    )


def _amount_requires_remarks(values):
    return values.get("extra_amount") is not None and not str(values.get("remarks") or "").strip()


def _effective_rows(s, rows, *, lock=True):
    keys = {(row.person_key, row.role) for row in rows if not row.errors}
    if not keys:
        return {}
    current = (
        EffectiveMonthlyAttendance.objects.filter(
            project=s.project,
            month=s.month,
            person_key__in={key[0] for key in keys},
            role__in={key[1] for key in keys},
        )
        .select_related("row__submission")
        .only(
            "person_key", "role", "values", "effective_at", "row", "row__submission__submitted_at"
        )
    )
    if lock:
        current = current.select_for_update(of=("self",))
    return {(record.person_key, record.role): record for record in current}


def _validate_retained_rows(s, rows, *, lock=True):
    """Preview may read without locks; writers revalidate after acquiring project locks."""
    current = _effective_rows(s, rows, lock=lock)
    for row in rows:
        if row.errors:
            continue
        prior = current.get((row.person_key, row.role))
        merged = {**(prior.values if prior else {}), **row.values}
        if _amount_requires_remarks(merged):
            row.errors.append("amount_requires_remarks")
    return current


def _apply_rows(
    s,
    rows,
    effective_at,
    *,
    effective_rows=None,
    replace_missing=False,
    present_keys=None,
    preserve_person_keys=None,
):
    current_rows = effective_rows if effective_rows is not None else _effective_rows(s, rows)
    if present_keys is None:
        present_keys = {(row.person_key, row.role) for row in rows if row.person_key and row.role}
    if preserve_person_keys is None:
        preserve_person_keys = {row.person_key for row in rows if row.person_key and row.errors}
    for row in rows:
        if row.errors:
            continue
        key = (row.person_key, row.role)
        current = current_rows.get(key)
        # A stale candidate is a no-op, even if merging it would violate an invariant.
        if current and (
            current.row.submission.submitted_at,
            current.effective_at,
            current.row_id,
        ) >= (s.submitted_at, effective_at, row.pk):
            continue
        values = {**(current.values if current else {}), **row.values}
        if _amount_requires_remarks(values):
            # Review callers own the atomic transaction. Keep the candidate immutable
            # and roll back every applied row, review state, timestamp and Todo action.
            raise HttpError(409, "额外金额与备注的有效数据已变化，请驳回后重新提报")
        row.replaces_id = current.row_id if current else None
        row.updated = True
        row.effective_at = effective_at
        row.save(update_fields=["replaces", "updated", "effective_at"])
        if current:
            current.row = row
            current.values = values
            current.effective_at = effective_at
            current.save(update_fields=["row", "values", "effective_at"])
        else:
            current = EffectiveMonthlyAttendance.objects.create(
                project=s.project,
                month=s.month,
                person_key=row.person_key,
                role=row.role,
                row=row,
                values=values,
                effective_at=effective_at,
            )
        current_rows[key] = current
    if replace_missing:
        current = EffectiveMonthlyAttendance.objects.filter(
            project=s.project,
            month=s.month,
        ).select_related("row__submission")
        for record in current:
            key = (record.person_key, record.role)
            if key in present_keys or record.person_key in preserve_person_keys:
                continue
            if (record.row.submission.submitted_at, record.row.submission_id) >= (
                s.submitted_at,
                s.pk,
            ):
                continue
            record.delete()


def _lock_submission(submission_id):
    initial = get_object_or_404(MonthlyAttendanceSubmission, pk=submission_id)
    Project.objects.select_for_update().get(pk=initial.project_id)
    return MonthlyAttendanceSubmission.objects.select_for_update().get(pk=submission_id)


def _terminal_failure(s, code):
    s.read_status = "FAILED"
    s.error_code = code
    if isinstance(s, MonthlyAttendanceSubmission):
        s.approval_status = "NOT_REQUIRED"
    s.finished_at = timezone.now()
    s.lease_token = ""
    s.lease_expires_at = None
    s.save()
    record_business_operation(
        actor=s.actor,
        action="monthly_attendance.read"
        if isinstance(s, MonthlyAttendanceSubmission)
        else "attendance_batch.read",
        object_type="monthly_attendance_submission"
        if isinstance(s, MonthlyAttendanceSubmission)
        else "attendance_batch",
        object_id=s.pk,
        before={},
        after={"read_status": s.read_status, "error_code": code},
        reason=code,
    )


def read_monthly_attendance(submission_id):
    now = timezone.now()
    token = str(uuid4())
    with transaction.atomic():
        s = _lock_submission(submission_id)
        if (
            s.read_status not in ACTIVE
            or s.read_status == "RUNNING"
            and s.lease_expires_at
            and s.lease_expires_at > now
        ):
            return submission_result(s)
        try:
            attendance_project(s.actor, s.project_id, submit=True)
        except PermissionDenied:
            _terminal_failure(s, "authorization_revoked")
            return submission_result(s)
        if s.attempt >= MAX_ATTEMPTS:
            _terminal_failure(s, "retry_exhausted")
            return submission_result(s)
        s.read_status = "RUNNING"
        s.attempt += 1
        s.lease_token = token
        s.lease_expires_at = now + timedelta(minutes=5)
        s.save(update_fields=["read_status", "attempt", "lease_token", "lease_expires_at"])
    # External reads occur without holding project or submission locks.
    try:
        if s.source_kind == "ONLINE":
            snapshot = integration.read_project_table_source(
                integration.ProjectTableLocator(**s.source_snapshot["locator"]),
                header_profile="ATTENDANCE",
            )
            if not snapshot.complete or snapshot.errors:
                raise integration.ProjectTableSourceError("incomplete_source")
            missing = [
                column
                for column in integration.ATTENDANCE_COLUMNS
                if column not in snapshot.headers
            ]
            raw_rows = [
                (
                    r.record_key,
                    {
                        FIELDS[k]: v
                        for k, v in r.values.items()
                        if k in FIELDS and k in snapshot.headers
                    },
                )
                for r in snapshot.rows
            ]
        else:
            missing = []
            raw_rows = [("", r) for r in s.intent["rows"]]
        rows = _normalize(s, raw_rows)
    except Exception:
        # Upstream error text can contain payroll or credentials; persist code only.
        with transaction.atomic():
            s = _lock_submission(submission_id)
            if s.lease_token != token:
                return submission_result(s)
            if s.attempt >= MAX_ATTEMPTS:
                _terminal_failure(s, "source_read_failed")
            else:
                s.read_status = "QUEUED"
                s.error_code = "source_read_failed"
                s.lease_token = ""
                s.lease_expires_at = None
                s.dispatch_status = "READY"
                s.dispatch_token = ""
                s.dispatched_at = None
                s.save()
        return submission_result(s)
    with transaction.atomic():
        s = _lock_submission(submission_id)
        if s.lease_token != token:
            return submission_result(s)
        try:
            attendance_project(s.actor, s.project_id, submit=True)
        except PermissionDenied:
            _terminal_failure(s, "authorization_revoked")
            return submission_result(s)
        effective_rows = _validate_retained_rows(s, rows)
        MonthlyAttendanceRow.objects.bulk_create(rows)
        s.valid_count = sum(not r.errors for r in rows)
        s.error_count = len(rows) - s.valid_count
        s.read_status = (
            "FAILED" if not s.valid_count else "PARTIAL" if s.error_count else "SUCCEEDED"
        )
        s.missing_columns = missing
        s.error_code = "no_valid_rows" if not s.valid_count else ""
        s.finished_at = timezone.now()
        s.lease_token = ""
        s.lease_expires_at = None
        if not s.valid_count:
            s.approval_status = "NOT_REQUIRED"
        if not s.late and s.valid_count:
            _apply_rows(
                s,
                rows,
                s.finished_at,
                effective_rows=effective_rows,
                replace_missing=(
                    s.source_kind == "ONLINE" and s.kind == "WHOLE" and not s.error_count
                ),
            )
        s.save()
        if s.late and s.valid_count:
            from .attendance_reviews import open_attendance_review

            open_attendance_review(s)
        record_business_operation(
            actor=s.actor,
            action="monthly_attendance.read",
            object_type="monthly_attendance_submission",
            object_id=s.pk,
            before={},
            after=dict(
                project_id=s.project_id,
                month=s.month.strftime("%Y-%m"),
                read_status=s.read_status,
                approval_status=s.approval_status,
                valid_count=s.valid_count,
                error_count=s.error_count,
            ),
            reason=s.error_code,
        )
        return submission_result(s)


def _reserve_dispatch(s, now):
    """Called under project/submission locks, before registering a callback."""
    if s.dispatch_attempt >= MAX_ATTEMPTS:
        code = (
            "dispatch_timeout"
            if s.dispatch_status in {"SENT", "SENDING", "RESERVED"}
            else "dispatch_exhausted"
        )
        _terminal_failure(s, code)
        return None
    s.dispatch_attempt += 1
    s.dispatched_at = now
    s.dispatch_token = str(uuid4())
    s.dispatch_status = "RESERVED"
    s.save(update_fields=["dispatch_attempt", "dispatched_at", "dispatch_token", "dispatch_status"])
    return s.dispatch_token


def enqueue_monthly_attendance(submission_id, dispatch_token=None):
    from ..tasks import read_monthly_attendance_task

    with transaction.atomic():
        s = _lock_submission(submission_id)
        if s.read_status != "QUEUED":
            return False
        if dispatch_token is None:
            # Direct retry callers may reserve a fresh generation only when no delivery is live.
            if s.dispatch_status in {"RESERVED", "SENDING", "SENT"}:
                return False
            dispatch_token = _reserve_dispatch(s, timezone.now())
        if (
            not dispatch_token
            or s.dispatch_token != dispatch_token
            or s.dispatch_status != "RESERVED"
        ):
            return False
        s.dispatch_status = "SENDING"
        s.save(update_fields=["dispatch_status"])
    try:
        read_monthly_attendance_task.delay(submission_id)
        state = "SENT"
    except Exception:
        state = "FAILED"
    # Fenced update: a delayed earlier callback cannot overwrite the newer generation.
    MonthlyAttendanceSubmission.objects.filter(
        pk=submission_id,
        read_status="QUEUED",
        dispatch_token=dispatch_token,
        dispatch_status="SENDING",
    ).update(dispatch_status=state)
    return state == "SENT"


def recover_monthly_attendance(*, limit=100, stale_seconds=300):
    from django.db.models import Q

    if (
        type(limit) is not int
        or not 1 <= limit <= 100
        or type(stale_seconds) is not int
        or stale_seconds < 0
    ):
        raise ValueError("Invalid attendance recovery bounds")
    now = timezone.now()
    ids = list(
        MonthlyAttendanceSubmission.objects.filter(
            Q(read_status="QUEUED")
            & (
                Q(dispatched_at__isnull=True)
                | Q(dispatched_at__lte=now - timedelta(seconds=stale_seconds))
            )
            | Q(read_status="RUNNING", lease_expires_at__lte=now)
        )
        .order_by("submitted_at", "pk")
        .values_list("pk", flat=True)[:limit]
    )
    count = 0
    for pk in ids:
        with transaction.atomic():
            s = _lock_submission(pk)
            if s.read_status == "RUNNING":
                if not s.lease_expires_at or s.lease_expires_at > now:
                    continue
                if s.attempt >= MAX_ATTEMPTS:
                    _terminal_failure(s, "retry_exhausted")
                    continue
                s.read_status = "QUEUED"
                s.lease_token = ""
                s.lease_expires_at = None
                s.save(update_fields=["read_status", "lease_token", "lease_expires_at"])
            if (
                s.read_status != "QUEUED"
                or s.dispatched_at
                and s.dispatched_at > now - timedelta(seconds=stale_seconds)
            ):
                continue
            dispatch_token = _reserve_dispatch(s, now)
            if dispatch_token:
                transaction.on_commit(
                    lambda pk=pk, token=dispatch_token: enqueue_monthly_attendance(pk, token)
                )
                count += 1
    return count
