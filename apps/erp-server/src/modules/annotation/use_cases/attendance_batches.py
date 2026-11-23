"""Frozen multi-project preview and atomic project submission creation."""

from collections import Counter, defaultdict
from dataclasses import asdict
from uuid import uuid4

from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit.services import record_business_operation
from modules.integration import services as integration

from ..attendance_access import SUBMIT
from ..attendance_batch_queries import (
    accessible_projects,
    batch_authorization,
    batch_result,
    owned_batch,
)
from ..attendance_batch_schemas import (
    AttendanceBatchConfirmInput,
    AttendanceBatchInput,
    AttendanceBatchPreviewInput,
)
from ..attendance_clock import attendance_now
from ..attendance_queries import month_date, selectable_months
from ..attendance_roster import roster_snapshot
from ..models import AttendanceBatch, MonthlyAttendanceSubmission, Project
from .monthly_attendance import (
    _identity,
    _late,
    _text_value,
    complete_frozen_attendance,
    models_active,
    prepare_frozen_attendance,
)


def _submit_auth(actor):
    auth = batch_authorization(actor)
    if auth[1].get(SUBMIT, "none") == "none":
        raise PermissionDenied
    return auth


def create_attendance_batch(actor, data):
    from ..attendance_cutover import guard_legacy_attendance_write

    guard_legacy_attendance_write()
    created_at = timezone.now()
    business_at = attendance_now(real_now=created_at)
    payload = validated(AttendanceBatchInput, data)
    auth = _submit_auth(actor)
    intent = {**payload, "idempotency_key": str(payload["idempotency_key"]), "actor_id": auth[0].pk}
    previous = AttendanceBatch.objects.filter(idempotency_key=payload["idempotency_key"]).first()
    if previous:
        if previous.intent != intent:
            raise HttpError(409, "幂等键已用于其他批次")
        return batch_result(previous, auth)
    month = month_date(payload["month"])
    if payload["month"] not in selectable_months(at=business_at):
        raise HttpError(422, "只能提交当前月或上个月")
    try:
        locator = integration.resolve_project_table_source(payload["source_url"])
    except integration.ProjectTableSourceError:
        raise HttpError(422, "在线表来源无法唯一定位") from None
    if locator.kind != "SHEETS":
        raise HttpError(422, "整表批次仅支持指定飞书电子表格子表")
    try:
        with transaction.atomic():
            batch = AttendanceBatch.objects.create(
                actor=auth[0],
                month=month,
                created_at=created_at,
                business_submitted_at=business_at,
                intent=intent,
                idempotency_key=payload["idempotency_key"],
                source_snapshot=dict(url=payload["source_url"], locator=asdict(locator)),
            )
            from .attendance_batch_read import enqueue_attendance_batch
            from .monthly_attendance import _reserve_dispatch

            token = _reserve_dispatch(batch, timezone.now())
            transaction.on_commit(lambda: enqueue_attendance_batch(batch.pk, token))
            record_business_operation(
                actor=auth[0],
                action="attendance_batch.create",
                object_type="attendance_batch",
                object_id=batch.pk,
                before={},
                after={"month": payload["month"]},
                reason="",
            )
    except IntegrityError:
        previous = AttendanceBatch.objects.filter(
            idempotency_key=payload["idempotency_key"]
        ).first()
        if previous and previous.intent == intent:
            return batch_result(previous, auth)
        raise HttpError(409, "幂等键已用于其他批次") from None
    return batch_result(batch, auth)


def build_preview(batch, auth, choices, *, lock_effective=False, business_at=None):
    """One source pass, project queries and roster queries; no per-source-row ORM reads."""
    source_rows = list(batch.rows.order_by("source_row"))
    codes = {_text_value(r.raw_values.get("project_code")) for r in source_rows}
    projects = {
        p.project_code: p
        for p in accessible_projects(auth, submit=True).filter(
            project_code__in={code for code in codes if code}
        )
    }
    grouped = defaultdict(list)
    duplicates = Counter(
        (
            _text_value(r.raw_values.get("project_code")),
            _text_value(r.raw_values.get("employee_no")),
        )
        for r in source_rows
        if _text_value(r.raw_values.get("employee_no"))
    )
    by_number = {str(r.source_row): r for r in source_rows}
    for key in choices:
        if key not in by_number or not isinstance(choices[key], str):
            raise HttpError(422, "岗位选择必须指向本批次的真实源行")
    for row in source_rows:
        project = projects.get(_text_value(row.raw_values.get("project_code")))
        row.project = project
        row.candidate, row.available_roles = {}, []
        row.errors = ["project_unavailable"] if not project else []
        if project:
            grouped[project.pk].append(row)
        elif str(row.source_row) in choices:
            raise HttpError(422, "无法为未匹配项目行选择岗位")
    snapshot, normalized = {}, {}
    now = timezone.now()
    business_at = business_at if business_at is not None else attendance_now(real_now=now)
    for project in sorted(projects.values(), key=lambda p: p.pk):
        grouped_rows = grouped[project.pk]
        roster = roster_snapshot(project, business_at, batch.month)
        names = sorted({_text_value(r.raw_values.get("project_name")) or "" for r in grouped_rows})
        submission = MonthlyAttendanceSubmission(
            project=project,
            month=batch.month,
            actor=auth[0],
            submitted_at=now,
            business_submitted_at=business_at,
            source_kind="ONLINE",
            kind="WHOLE",
            roster_snapshot=roster,
            source_snapshot={
                **batch.source_snapshot,
                "project_code": project.project_code,
                "project_name": project.project_name,
                "source_project_names": names,
            },
            intent={"role_choices": {}},
            idempotency_key=uuid4(),
        )
        raw_rows = []
        for row in grouped_rows:
            item = _identity(row.raw_values, roster)
            row.available_roles = item["roles"] if item else []
            role = choices.get(str(row.source_row), "")
            if role and role not in row.available_roles:
                raise HttpError(422, "所选岗位不属于源行对应的项目人员")
            raw_rows.append((str(row.source_row), {**row.raw_values, "role": role}))
        prepared = prepare_frozen_attendance(
            submission, raw_rows, accepted_project_names=names, lock_effective=lock_effective
        )
        for row, candidate in zip(grouped_rows, prepared, strict=True):
            key = (
                _text_value(row.raw_values.get("project_code")),
                _text_value(row.raw_values.get("employee_no")),
            )
            if key[1] and duplicates[key] > 1:
                candidate.errors = ["duplicate_employee"]
            row.candidate = {
                k: getattr(candidate, k)
                for k in ("person_key", "employee_no", "name", "role", "values")
            }
            row.errors = candidate.errors
        snapshot[str(project.pk)] = dict(
            project_code=project.project_code, project_name=project.project_name, roster=roster
        )
        normalized[project.pk] = (submission, prepared)
    fingerprint = {
        "projects": snapshot,
        "rows": [
            dict(
                source_row=r.source_row,
                project_id=r.project_id,
                candidate=r.candidate,
                errors=r.errors,
                available_roles=r.available_roles,
            )
            for r in source_rows
        ],
    }
    return source_rows, fingerprint, normalized


def save_preview(batch, auth, choices):
    rows, fingerprint, _ = build_preview(batch, auth, choices)
    batch.rows.model.objects.bulk_update(
        rows, ["project", "candidate", "errors", "available_roles"]
    )
    batch.validation_snapshot = fingerprint
    batch.role_choices = choices
    batch.valid_count = sum(not r.errors for r in rows)
    batch.error_count = len(rows) - batch.valid_count
    batch.save()


@transaction.atomic
def preview_attendance_batch(actor, batch_id, data):
    payload = validated(AttendanceBatchPreviewInput, data)
    batch, auth = owned_batch(actor, batch_id, lock=True)
    _submit_auth(actor)
    if (
        batch.version != payload["version"]
        or batch.confirmed_at
        or batch.read_status
        not in (
            {"SUCCEEDED", "FAILED"}
            if payload["refresh_source"] or batch.error_code == "no_valid_rows"
            else {"SUCCEEDED"}
        )
    ):
        raise HttpError(409, "批次已更新或尚未读取完成，请刷新")
    if payload["refresh_source"]:
        from ..attendance_cutover import guard_legacy_attendance_write

        guard_legacy_attendance_write()
        if batch.month.strftime("%Y-%m") not in selectable_months(at=attendance_now()):
            raise HttpError(422, "只能重新读取当前月或上个月")
        from .attendance_batch_read import enqueue_attendance_batch
        from .monthly_attendance import _reserve_dispatch

        now = timezone.now()
        replacement = AttendanceBatch.objects.create(
            actor=batch.actor,
            month=batch.month,
            created_at=now,
            business_submitted_at=attendance_now(real_now=now),
            idempotency_key=uuid4(),
            intent={"reread_of": batch.pk},
            source_snapshot={
                "url": batch.source_snapshot["url"],
                "locator": batch.source_snapshot["locator"],
                "reread_of": batch.pk,
            },
        )
        batch.read_status = "SUPERSEDED"
        batch.version += 1
        batch.save(update_fields=["read_status", "version"])
        token = _reserve_dispatch(replacement, now)
        transaction.on_commit(lambda: enqueue_attendance_batch(replacement.pk, token))
        record_business_operation(
            actor=actor,
            action="attendance_batch.reread",
            object_type="attendance_batch",
            object_id=batch.pk,
            before={},
            after={"replacement_id": replacement.pk},
            reason="重新读取来源",
        )
        return batch_result(replacement, auth)
    choices = {**batch.role_choices, **payload["role_choices"]}
    save_preview(batch, auth, choices)
    batch.read_status = "SUCCEEDED" if batch.valid_count else "FAILED"
    batch.error_code = "" if batch.valid_count else "no_valid_rows"
    batch.version += 1
    batch.save(update_fields=["version", "read_status", "error_code"])
    return batch_result(batch, auth)


@transaction.atomic
def _confirm_attendance_batch(actor, batch_id, payload):
    at = timezone.now()
    business_at = attendance_now(real_now=at)
    batch, auth = owned_batch(actor, batch_id, lock=True)
    _submit_auth(actor)
    intent = {**payload, "idempotency_key": str(payload["idempotency_key"])}
    if batch.confirmed_at:
        if batch.confirm_intent == intent:
            return batch_result(batch, auth)
        raise HttpError(409, "批次已经确认")
    if batch.version != payload["version"] or batch.read_status != "SUCCEEDED":
        raise HttpError(409, "批次已更新或尚未读取完成，请刷新")
    if batch.month.strftime("%Y-%m") not in selectable_months(at=business_at):
        raise HttpError(422, "只能提交当前月或上个月")
    project_ids = sorted(int(pk) for pk in batch.validation_snapshot.get("projects", {}))
    list(Project.objects.select_for_update().filter(pk__in=project_ids).order_by("pk"))
    # Fresh authorization follows the project locks, independent of the preview's access.
    auth = _submit_auth(actor)
    authorized = set(
        accessible_projects(auth, submit=True)
        .filter(pk__in=project_ids)
        .values_list("pk", flat=True)
    )
    if authorized != set(project_ids):
        raise PermissionDenied
    choices = {**batch.role_choices, **payload["role_choices"]}
    rows, fingerprint, normalized = build_preview(
        batch, auth, choices, lock_effective=True, business_at=business_at
    )
    if fingerprint != batch.validation_snapshot:
        raise HttpError(409, "项目、人员、岗位或有效值约束已变化，请重新预览")
    valid = [r for r in rows if not r.errors]
    if not valid:
        raise HttpError(422, "没有可提交的有效行")
    if len(valid) != len(rows) and not payload["exclude_errors"]:
        raise HttpError(422, "请明确确认排除全部异常行")
    mismatches = {
        pk
        for pk, (s, _) in normalized.items()
        if s.source_snapshot["source_project_names"] != [s.source_snapshot["project_name"]]
        and any(not r.errors and r.project_id == pk for r in rows)
    }
    confirmed = set(payload["confirmed_name_project_ids"])
    if not mismatches.issubset(confirmed) or confirmed - set(project_ids):
        raise HttpError(422, "请明确确认项目名称差异")
    from .attendance_edits import conflict_keys

    for pk in sorted(normalized):
        submission, prepared = normalized[pk]
        present_keys = {
            (row.person_key, row.role) for row in prepared if row.person_key and row.role
        }
        preserve_person_keys = {row.person_key for row in prepared if row.person_key and row.errors}
        prepared = [r for r in prepared if not r.errors]
        if not prepared:
            continue
        keys = {(r.person_key, r.role) for r in prepared}
        if MonthlyAttendanceSubmission.objects.filter(
            project_id=pk, month=batch.month, kind="WHOLE"
        ).filter(models_active()).exists() or conflict_keys(pk, batch.month, keys):
            raise HttpError(409, "本项目统计月有重叠的待读取或待审批提交")
        submission.batch = batch
        submission.submitted_at = at
        submission.business_submitted_at = business_at
        submission.late = _late(batch.month, business_at)
        submission.approval_status = "PENDING_REVIEW" if submission.late else "NOT_REQUIRED"
        submission.intent = {"batch_id": batch.pk, "role_choices": choices}
        complete_frozen_attendance(
            submission,
            prepared,
            present_keys=present_keys,
            preserve_person_keys=preserve_person_keys,
        )
    batch.confirmed_at, batch.confirm_key, batch.confirm_intent = (
        at,
        payload["idempotency_key"],
        intent,
    )
    batch.version += 1
    batch.save(update_fields=["confirmed_at", "confirm_key", "confirm_intent", "version"])
    record_business_operation(
        actor=auth[0],
        action="attendance_batch.confirm",
        object_type="attendance_batch",
        object_id=batch.pk,
        before={},
        after=dict(
            valid_count=len(valid),
            excluded_source_rows=[r.source_row for r in rows if r.errors],
            confirmed_name_project_ids=sorted(confirmed),
            version=batch.version,
        ),
        reason="",
    )
    return batch_result(batch, auth)


def confirm_attendance_batch(actor, batch_id, data):
    from ..attendance_cutover import guard_legacy_attendance_write

    guard_legacy_attendance_write()
    payload = validated(AttendanceBatchConfirmInput, data)
    try:
        return _confirm_attendance_batch(actor, batch_id, payload)
    except IntegrityError:
        raise HttpError(409, "项目月或幂等键冲突，请刷新") from None
