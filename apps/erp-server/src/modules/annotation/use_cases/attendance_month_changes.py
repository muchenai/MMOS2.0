"""Frozen PM-month changes, versioned preview and atomic publication."""

from dataclasses import asdict
from datetime import timedelta
from functools import wraps

from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.approval import services as approvals
from modules.audit.services import record_business_operation
from modules.hr.models import Person
from modules.integration import services as integration

from ..attendance_access import REVIEW, SUBMIT, allowed
from ..attendance_clock import SHANGHAI, attendance_now, is_late
from ..attendance_month_access import authorized_targets, month_authorization, require_month_access
from ..attendance_month_write_schemas import (
    AttendanceMonthConfirmInput,
    AttendanceMonthCreateInput,
    AttendanceMonthEditInput,
    AttendanceMonthFillInput,
    AttendanceMonthRetryInput,
    AttendanceMonthReviewInput,
    AttendanceMonthVersionInput,
)
from ..attendance_queries import month_date
from ..attendance_values import EDITABLE
from ..models import (
    AttendanceMonth,
    AttendanceMonthChange,
    AttendanceMonthEffective,
    AttendanceMonthRow,
    Project,
)
from .attendance_month_validation import effective_key, prepare_rows, target_key
from .project_attendance_evidence import attendance_sheet_reused

ACTIVE = ("QUEUED", "RUNNING", "PREVIEW", "PENDING_REVIEW")
SOURCE_CORRECTION_REQUIRED = {"no_valid_rows", "duplicate_employee"}
APPROVAL_TYPE = "PM_MONTH_ATTENDANCE"
OBJECT_TYPE = "attendance_month_change"


def atomic_command(function):
    @wraps(function)
    def execute(*args, **kwargs):
        try:
            with transaction.atomic():
                return function(*args, **kwargs)
        except IntegrityError:
            raise HttpError(409, "出勤版本或幂等键发生并发冲突，请刷新") from None

    return execute


def _audit(actor, change, action):
    record_business_operation(
        actor=actor,
        action=action,
        object_type=OBJECT_TYPE,
        object_id=change.pk,
        before={},
        after={
            "month_id": change.month_id,
            "owner_pm_id": change.month.owner_pm_id,
            "month": str(change.month.month),
            "version": change.version,
            "status": change.status,
            "kind": change.kind,
            "valid_count": change.valid_count,
            "error_count": change.error_count,
        },
        reason="",
    )


def _month_lock(month_id):
    from modules.organization.services import lock_structure_mutation

    # Match existing project/PA/organization writers before acquiring Person or
    # Project locks; otherwise a collaborating PM's PA assignment can invert them.
    lock_structure_mutation()
    identity = get_object_or_404(AttendanceMonth.objects.only("owner_pm_id"), pk=month_id)
    # Scope updates take this same stable owner lock before their responsibility row.
    Person.objects.select_for_update(no_key=True).get(pk=identity.owner_pm_id)
    return get_object_or_404(
        AttendanceMonth.objects.select_for_update(of=("self",)).select_related("owner_pm"),
        pk=month_id,
    )


def _change_lock(change_id):
    identity = get_object_or_404(AttendanceMonthChange.objects.only("month_id"), pk=change_id)
    month = _month_lock(identity.month_id)
    # Project role mutations use this same project lock. Both submitter and
    # reviewer authorization below must be read after it has been acquired.
    list(
        Project.objects.select_for_update()
        .filter(pk__in=AttendanceMonthRow.objects.filter(change_id=change_id).values("project_id"))
        .order_by("pk")
    )
    change = (
        AttendanceMonthChange.objects.select_for_update(of=("self",))
        .select_related("actor")
        .get(pk=change_id)
    )
    change.month = month
    return change


def _intent(payload, actor, **extra):
    return {
        **payload,
        "idempotency_key": str(payload["idempotency_key"]),
        "actor_id": actor.pk,
        **extra,
    }


def _replay(actor, intent):
    previous = AttendanceMonthChange.objects.filter(
        idempotency_key=intent["idempotency_key"]
    ).first()
    if previous and previous.intent != intent:
        raise HttpError(409, "幂等键已用于其他出勤提交")
    return attendance_month_change_detail(actor, previous.pk) if previous else None


def _assert_month(month, at):
    current = at.astimezone(SHANGHAI).date().replace(day=1)
    previous = (current - timedelta(days=1)).replace(day=1)
    if month not in (current, previous):
        raise HttpError(422, "只能提交当前月或上个月")


def _assert_no_conflict(month, keys=None, *, excluding=None):
    active = AttendanceMonthChange.objects.filter(month=month, status__in=ACTIVE).exclude(
        pk=excluding
    )
    if keys is None:
        conflict = active.exists()
    else:
        conflict = active.filter(kind="ONLINE").exists()
        # Local changes reserve their known target/person keys, even before approval.
        if not conflict:
            conflict = any(
                effective_key(row) in keys
                for row in AttendanceMonthRow.objects.filter(change__in=active, errors=[])
            )
        if not conflict:
            reserved_missing = {
                item["id"]
                for change in active.filter(kind="ONLINE", status="PREVIEW")
                for item in change.preview_snapshot.get("missing", [])
            }
            conflict = any(
                effective_key(row) in keys
                for row in AttendanceMonthEffective.objects.filter(
                    pk__in=reserved_missing, month=month
                )
            )
    if conflict:
        raise HttpError(409, "此月表有涉及相同记录的在途提交，请先完成处理")


def ensure_attendance_month(actor, data):
    month = month_date(data["month"])
    _assert_month(month, attendance_now())
    _, owner, targets = authorized_targets(actor, data["owner_pm_id"], month, submit=True)
    if not targets:
        raise PermissionDenied
    record, _ = AttendanceMonth.objects.get_or_create(owner_pm=owner, month=month)
    from ..attendance_month_queries import month_detail

    return month_detail(actor, record.pk)


def _require_full_scope(month, targets):
    from ..attendance_month_access import responsibility_query
    from ..attendance_pm_tenure import former_pm_project_ids

    required = {
        ("PROJECT", pk)
        for pk in Project.objects.filter(pm_id=month.owner_pm_id).values_list("pk", flat=True)
    }
    required.update(("PROJECT", pk) for pk in former_pm_project_ids(month.owner_pm_id, month.month))
    required.update(target_key(row) for row in responsibility_query(month.owner_pm_id, month.month))
    required.update(
        target_key(row)
        for row in AttendanceMonthEffective.objects.filter(month=month, is_removed=False)
    )
    if not required.issubset(targets):
        raise PermissionDenied("完整月表需要全部归集对象的提报权限")


def _is_replaced(change):
    return (
        change.status == "APPLIED"
        and AttendanceMonthChange.objects.filter(
            month_id=change.month_id, kind="ONLINE", status="APPLIED"
        )
        .filter(
            Q(submitted_at__gt=change.submitted_at)
            | Q(submitted_at=change.submitted_at, pk__gt=change.pk)
        )
        .exists()
    )


def create_attendance_month_change(actor, data):
    submitted_at = timezone.now()
    business_at = attendance_now(real_now=submitted_at)
    payload = validated(AttendanceMonthCreateInput, data)
    _, owner, targets = authorized_targets(
        actor, payload["owner_pm_id"], payload["month"], submit=True
    )
    if not targets:
        raise PermissionDenied
    intent = _intent(payload, actor)
    replay = _replay(actor, intent)
    if replay:
        return replay
    month = month_date(payload["month"])
    _assert_month(month, business_at)
    try:
        locator = integration.resolve_project_table_source(payload["source_url"])
    except integration.ProjectTableSourceError:
        raise HttpError(422, "无法定位飞书在线表子表") from None
    if locator.kind != "SHEETS":
        raise HttpError(422, "月度出勤仅支持飞书电子表格子表")
    try:
        with transaction.atomic():
            from modules.organization.services import lock_structure_mutation

            lock_structure_mutation()
            record, _ = AttendanceMonth.objects.get_or_create(owner_pm=owner, month=month)
            record = _month_lock(record.pk)
            _, _, full_targets = require_month_access(actor, record, submit=True)
            _require_full_scope(record, full_targets)
            replay = _replay(actor, intent)
            if replay:
                return replay
            _assert_no_conflict(record)
            change = AttendanceMonthChange.objects.create(
                month=record,
                actor=actor,
                submitted_at=submitted_at,
                business_submitted_at=business_at,
                late=is_late(month, business_at),
                intent=intent,
                idempotency_key=payload["idempotency_key"],
                source_snapshot={"url": payload["source_url"], "locator": asdict(locator)},
            )
            _audit(actor, change, "attendance.month_read_requested")
            transaction.on_commit(lambda: enqueue_attendance_month_change(change.pk))
    except IntegrityError:
        replay = _replay(actor, intent)
        if replay:
            return replay
        raise HttpError(409, "月表或幂等键发生并发冲突，请刷新") from None
    return attendance_month_change_detail(actor, change.pk)


def _save_preview(change, source_rows):
    candidates, missing, token = prepare_rows(change, source_rows)
    # Source/candidates may be refreshed only before final confirmation.
    change.rows.all().delete()
    AttendanceMonthRow.objects.bulk_create(candidates)
    change.valid_count = sum(not r.errors for r in candidates)
    change.error_count = len(candidates) - change.valid_count
    if any("duplicate_employee" in row.errors for row in candidates):
        change.error_code = "duplicate_employee"
    else:
        change.error_code = "" if change.valid_count else "no_valid_rows"
    change.status = "FAILED" if change.error_code else "PREVIEW"
    change.preview_snapshot = (
        {}
        if change.error_code
        else {
            "token": token,
            "missing": [{"id": e.pk, "version": e.version} for e in missing],
        }
    )
    change.version += 1
    change.finished_at = timezone.now()
    change.lease_token, change.lease_expires_at = "", None
    change.save()


@atomic_command
def preview_attendance_month_change(actor, change_id, data):
    payload = validated(AttendanceMonthVersionInput, data)
    change = _change_lock(change_id)
    require_month_access(actor, change.month, submit=True)
    if change.version != payload["version"] or change.status != "PREVIEW":
        raise HttpError(409, "预览已变化或该提交不可预览")
    _save_preview(change, [(r.ordinal, r.raw_values) for r in change.rows.order_by("ordinal")])
    return attendance_month_change_detail(actor, change.pk)


def _frozen_rows_permitted(change):
    list(
        Project.objects.select_for_update()
        .filter(pk__in=change.rows.filter(errors=[]).values("project_id"))
        .order_by("pk")
    )
    _, _, targets = require_month_access(change.actor, change.month, submit=True)
    if change.kind == "ONLINE":
        _require_full_scope(change.month, targets)
    rows = list(change.rows.filter(errors=[]).select_related("person"))
    for row in rows:
        if target_key(row) not in targets:
            raise HttpError(409, "原提交人的出勤负责范围已变化，请重新提报")
    return rows


def _apply(change, at):
    if (
        _is_replaced(change)
        or AttendanceMonthChange.objects.filter(month=change.month, status="APPLIED")
        .filter(
            Q(submitted_at__gt=change.submitted_at)
            | Q(submitted_at=change.submitted_at, pk__gt=change.pk)
        )
        .exists()
        and change.kind == "ONLINE"
    ):
        raise HttpError(409, "已有更新月表生效，请重新提报")
    rows = _frozen_rows_permitted(change)
    existing = {
        effective_key(e): e
        for e in AttendanceMonthEffective.objects.select_for_update().filter(month=change.month)
    }
    for row in rows:
        key = effective_key(row)
        current = existing.get(key)
        if current and (current.submitted_at, current.effective_at, current.row_id) >= (
            change.submitted_at,
            at,
            row.pk,
        ):
            if change.kind == "ONLINE":
                raise HttpError(409, "有效出勤已更新，请重新提报")
            continue
        if current and (
            current.pk != row.expected_effective_id
            or current.version != row.expected_effective_version
        ):
            raise HttpError(409, "有效出勤已变化，请驳回后重新提报")
        if not current and row.expected_effective_id is not None:
            raise HttpError(409, "原有效出勤不存在，请重新提报")
        if current:
            current.row = row
            current.values = row.values
            current.is_removed = row.action == "REMOVE"
            current.submitted_at = change.submitted_at
            current.effective_at = at
            current.version += 1
            current.save()
        else:
            current = AttendanceMonthEffective.objects.create(
                month=change.month,
                project_id=row.project_id,
                department_id=row.department_id,
                person_id=row.person_id,
                row=row,
                values=row.values,
                submitted_at=change.submitted_at,
                effective_at=at,
                is_removed=row.action == "REMOVE",
            )
        existing[key] = current
    change.status = "APPLIED"
    change.finished_at = at
    change.month.version += 1
    change.month.save(update_fields=["version"])


def _publish_or_review(change, at):
    if change.late:
        change.status = "PENDING_REVIEW"
        approvals.open_business_task(
            approval_type=APPROVAL_TYPE,
            object_type=OBJECT_TYPE,
            object_id=change.pk,
            initiator_id=change.actor_id,
            round=1,
            snapshot={
                "month_id": change.month_id,
                "owner_pm_id": change.month.owner_pm_id,
                "month": str(change.month.month),
                "version": change.version + 1,
                "project_name": (
                    f"{change.month.owner_pm.name} · {change.month.month:%Y-%m} 月度出勤"
                ),
            },
        )
    else:
        _apply(change, at)
    change.version += 1
    change.save()


@atomic_command
def confirm_attendance_month_change(actor, change_id, data):
    payload = validated(AttendanceMonthConfirmInput, data)
    change = _change_lock(change_id)
    _, _, actor_targets = require_month_access(actor, change.month, submit=True)
    intent = {**payload, "idempotency_key": str(payload["idempotency_key"]), "actor_id": actor.pk}
    if change.confirm_key:
        if change.confirm_intent != intent:
            raise HttpError(409, "提交已经确认")
        return attendance_month_change_detail(actor, change.pk)
    if (
        change.status != "PREVIEW"
        or change.version != payload["version"]
        or payload["preview_token"] != change.preview_snapshot.get("token")
    ):
        raise HttpError(409, "预览已更新，请刷新后确认")
    rows = list(change.rows.order_by("ordinal"))
    _, missing, token = prepare_rows(change, [(r.ordinal, r.raw_values) for r in rows])
    if token != payload["preview_token"]:
        raise HttpError(409, "来源校验或当前有效数据已变化，请重新预览")
    if not any(not r.errors for r in rows):
        raise HttpError(422, "没有可提交的有效行")
    if any(r.errors for r in rows):
        raise HttpError(422, "完整月表存在异常行，请修正后重新提报")
    _require_full_scope(change.month, actor_targets)
    requested = {r["id"]: r["version"] for r in payload["remove_effective_rows"]}
    if len(requested) != len(payload["remove_effective_rows"]):
        raise HttpError(422, "移除条目不可重复")
    missing_by_id = {e.pk: e for e in missing}
    if any(
        pk not in missing_by_id or missing_by_id[pk].version != version
        for pk, version in requested.items()
    ):
        raise HttpError(409, "移除清单与预览不一致")
    requested = {e.pk: e.version for e in missing}
    valid = [r for r in rows if not r.errors]
    if any(target_key(r) not in actor_targets for r in valid) or any(
        target_key(missing_by_id[pk]) not in actor_targets for pk in requested
    ):
        raise PermissionDenied
    ordinal = max((r.ordinal for r in rows), default=0)
    for pk in sorted(requested):
        prior = missing_by_id[pk]
        ordinal += 1
        AttendanceMonthRow.objects.create(
            change=change,
            ordinal=ordinal,
            project_id=prior.project_id,
            department_id=prior.department_id,
            person_id=prior.person_id,
            employee_no=prior.row.employee_no,
            name=prior.row.name,
            values=prior.values,
            action="REMOVE",
            scope_snapshot=prior.row.scope_snapshot,
            expected_effective_id=prior.pk,
            expected_effective_version=prior.version,
        )
    change.confirm_key = payload["idempotency_key"]
    change.confirm_intent = intent
    change.confirmed_at = timezone.now()
    _publish_or_review(change, change.confirmed_at)
    _audit(actor, change, "attendance.month_confirmed")
    return attendance_month_change_detail(actor, change.pk)


def _review_allowed(actor, change):
    fresh, scopes, person = month_authorization(actor)
    if fresh.pk == change.actor_id or person == change.month.owner_pm_id:
        return False
    rows = change.rows.filter(errors=[])
    if not rows.exists() or scopes.get(REVIEW, "none") == "none":
        return False
    if scopes.get(REVIEW) == "all":
        return True
    if rows.filter(department__isnull=False).exists() and scopes.get(REVIEW) != "all_except_self":
        return False
    projects = Project.objects.filter(pk__in=rows.values("project_id")).prefetch_related(
        "role_assignments"
    )
    return all(allowed(project, scopes, person, REVIEW) for project in projects)


@atomic_command
def review_attendance_month_change(actor, change_id, data, *, task_id=None):
    payload = validated(AttendanceMonthReviewInput, data)
    change = _change_lock(change_id)
    if not _review_allowed(actor, change):
        raise PermissionDenied
    intent = _intent(payload, actor)
    if change.review_intent:
        if change.review_intent != intent:
            raise HttpError(409, "审批已经处理")
        return attendance_month_change_detail(actor, change.pk)
    task = approvals.current_business_task(
        approval_type=APPROVAL_TYPE, object_id=change.pk, lock=True
    )
    if (
        change.status != "PENDING_REVIEW"
        or change.version != payload["version"]
        or not task
        or task.status != "PENDING"
        or task_id is not None
        and task.pk != task_id
    ):
        raise HttpError(409, "审批已更新，请刷新")
    reason = payload["reason"].strip()
    if payload["decision"] == "RETURN" and not reason:
        raise HttpError(422, "驳回必须填写原因")
    at = timezone.now()
    if payload["decision"] == "APPROVE":
        _apply(change, at)
    else:
        change.status = "REJECTED"
        change.finished_at = at
    change.reviewer = actor
    change.reviewed_at = at
    change.review_reason = reason
    change.review_intent = intent
    change.version += 1
    change.save()
    approvals.record_business_review(
        approval_type=APPROVAL_TYPE,
        object_type=OBJECT_TYPE,
        object_id=change.pk,
        actor_id=actor.pk,
        decision=payload["decision"],
        reason=reason,
        version=change.version,
        round=1,
        decided_at=at,
    )
    approvals.finish_business_task(
        approval_type=APPROVAL_TYPE,
        object_id=change.pk,
        actor_id=actor.pk,
        status=payload["decision"],
        at=at,
    )
    _audit(actor, change, "attendance.month_reviewed")
    return attendance_month_change_detail(actor, change.pk)


def _cancel_allowed(actor, change):
    from ..attendance_month_access import MANAGE_SCOPE

    fresh, scopes, person = month_authorization(actor)
    authorized = (
        fresh.pk == change.actor_id
        or scopes.get(MANAGE_SCOPE) == "all"
        or (person == change.month.owner_pm_id and scopes.get(SUBMIT, "none") != "none")
    )
    return (
        authorized
        and change.kind == "ONLINE"
        and not change.confirmed_at
        and change.status in {"QUEUED", "RUNNING", "PREVIEW", "FAILED"}
    )


@atomic_command
def cancel_attendance_month_change(actor, change_id, data):
    payload = validated(AttendanceMonthRetryInput, data)
    change = _change_lock(change_id)
    intent = _intent(payload, actor)
    if change.status == "CANCELLED" and change.source_snapshot.get("cancel_intent") == intent:
        month_authorization(actor)
        return {"id": change.pk, "status": change.status, "version": change.version}
    if not _cancel_allowed(actor, change):
        raise PermissionDenied
    if change.version != payload["version"]:
        raise HttpError(409, "提交版本已变化，请刷新")
    change.status = "CANCELLED"
    change.finished_at = timezone.now()
    change.lease_token = ""
    change.lease_expires_at = None
    change.source_snapshot["cancel_intent"] = intent
    change.version += 1
    change.save()
    _audit(actor, change, "attendance.month_cancelled")
    return {"id": change.pk, "status": change.status, "version": change.version}


def _target_presentation(row):
    kind, target_id = target_key(row)
    return {
        "target_kind": kind,
        "target_id": target_id,
        "target_name": row.scope_snapshot.get("target_name", ""),
    }


def attendance_month_change_detail(actor, change_id):
    change = get_object_or_404(
        AttendanceMonthChange.objects.select_related("month__owner_pm", "actor"), pk=change_id
    )
    can_review = _review_allowed(actor, change)
    try:
        _, _, read_targets = require_month_access(actor, change.month)
    except PermissionDenied:
        read_targets = {}
    try:
        _, _, submit_targets = require_month_access(actor, change.month, submit=True)
    except PermissionDenied:
        submit_targets = {}
    if not read_targets and not submit_targets and not can_review:
        raise PermissionDenied
    rows = list(
        change.rows.select_related("project")
        .prefetch_related("project__role_assignments")
        .order_by("ordinal")
    )
    _, review_scopes, review_person = month_authorization(actor)
    visible = []
    hidden = False
    source_readable = (
        change.kind == "ONLINE" and bool(rows) and (change.actor_id == actor.pk or can_review)
    )
    for row in rows:
        key = target_key(row)
        review_readable = can_review and (
            review_scopes.get(REVIEW) == "all"
            or (row.project_id and allowed(row.project, review_scopes, review_person, REVIEW))
            or (row.department_id and review_scopes.get(REVIEW) == "all_except_self")
        )
        readable = review_readable or key in read_targets
        source_readable = source_readable and readable
        in_scope = readable or key in submit_targets
        if not in_scope and not (change.actor_id == actor.pk and row.errors):
            hidden = True
            continue
        visible.append(
            {
                "id": row.pk,
                "ordinal": row.ordinal,
                **_target_presentation(row),
                "person_id": row.person_id if in_scope else None,
                "employee_no": row.employee_no,
                "name": row.name if in_scope else str(row.raw_values.get("name") or "")[:128],
                "action": row.action,
                "errors": row.errors,
                "values": row.values if readable else None,
                "raw_values": {
                    k: v
                    for k, v in row.raw_values.items()
                    if k
                    in {
                        "employee_no",
                        "name",
                        "project_code",
                        "project_name",
                        "project_manager",
                        *EDITABLE,
                    }
                }
                if readable or change.actor_id == actor.pk and row.errors
                else None,
                "expected_effective_id": row.expected_effective_id if in_scope else None,
                "expected_effective_version": row.expected_effective_version if in_scope else None,
            }
        )
    missing = []
    if change.status == "PREVIEW":
        expected = {r["id"]: r["version"] for r in change.preview_snapshot.get("missing", [])}
        for e in AttendanceMonthEffective.objects.filter(
            month=change.month, pk__in=expected, is_removed=False
        ).select_related("row"):
            key = target_key(e)
            if key not in submit_targets:
                continue
            missing.append(
                {
                    "id": e.pk,
                    "version": expected[e.pk],
                    **_target_presentation(e.row),
                    "person_id": e.person_id,
                    "employee_no": e.row.employee_no,
                    "name": e.row.name,
                    "values": e.values if key in read_targets else None,
                }
            )
    writable = bool(submit_targets)
    source_url = change.source_snapshot.get("url", "") if source_readable else ""
    if source_url and attendance_sheet_reused(change):
        source_url = ""
    return {
        "id": change.pk,
        "month_id": change.month_id,
        "owner_pm_id": change.month.owner_pm_id,
        "owner_pm_name": change.month.owner_pm.name,
        "month": change.month.month.strftime("%Y-%m"),
        "actor_id": change.actor_id,
        "actor_name": change.actor.get_username(),
        "kind": change.kind,
        "is_replaced": _is_replaced(change),
        "status": "RESTRICTED" if hidden else change.status,
        "submitted_at": change.submitted_at,
        "late": change.late,
        "version": change.version,
        "source_url": source_url,
        "preview_token": change.preview_snapshot.get("token", "") if writable else "",
        "valid_count": sum(not r["errors"] for r in visible),
        "error_count": sum(bool(r["errors"]) for r in visible),
        "error_code": change.error_code if not hidden else "",
        "rows": visible,
        "missing_records": missing,
        "can_confirm": writable
        and not hidden
        and change.status == "PREVIEW"
        and not change.error_count
        and all(target_key(r) in submit_targets for r in rows if not r.errors),
        "can_review": can_review and change.status == "PENDING_REVIEW",
        "can_cancel": _cancel_allowed(actor, change),
        "can_retry": writable
        and change.actor_id == actor.pk
        and change.kind == "ONLINE"
        and change.status == "FAILED"
        and change.attempt < 3
        and change.error_code not in SOURCE_CORRECTION_REQUIRED,
        "review_reason": change.review_reason if not hidden else "",
        "reviewed_at": change.reviewed_at,
    }


def attendance_month_changes(actor, month_id, query):
    from django.db.models import Count, Q

    from modules.iam.services import user_display_names

    from ..attendance_month_access import target_filter
    from ..attendance_queries import pagination

    month = get_object_or_404(AttendanceMonth, pk=month_id)
    try:
        _, _, targets = require_month_access(actor, month)
    except PermissionDenied:
        _, _, targets = require_month_access(actor, month, submit=True)
    offset, limit = pagination(query)
    visible = target_filter(targets, "rows__") | Q(actor=actor)
    rows = month.changes.filter(visible).distinct().order_by("-submitted_at", "-pk")
    total = rows.count()
    page = list(rows[offset : offset + limit])
    counts = {
        row["change_id"]: row
        for row in AttendanceMonthRow.objects.filter(change_id__in=[c.pk for c in page])
        .values("change_id")
        .annotate(
            total=Count("pk"),
            visible=Count("pk", filter=target_filter(targets) | Q(change__actor=actor)),
            valid=Count(
                "pk", filter=Q(errors=[]) & (target_filter(targets) | Q(change__actor=actor))
            ),
            invalid=Count(
                "pk", filter=~Q(errors=[]) & (target_filter(targets) | Q(change__actor=actor))
            ),
        )
    }
    names = user_display_names(change.actor_id for change in page)
    items = []
    for change in page:
        count = counts.get(change.pk, {"total": 0, "visible": 0, "valid": 0, "invalid": 0})
        items.append(
            {
                "id": change.pk,
                "actor_id": change.actor_id,
                "actor_name": names.get(change.actor_id, "姓名未维护"),
                "submitted_at": change.submitted_at,
                "kind": change.kind,
                "is_replaced": _is_replaced(change),
                "status": change.status if count["total"] == count["visible"] else "RESTRICTED",
                "valid_count": count["valid"],
                "error_count": count["invalid"],
                "late": change.late,
                "version": change.version,
            }
        )
    return {
        "total": total,
        "items": items,
    }


def _local_change(actor, month, raw_rows, payload, *, kind, at, business_at, extra_intent):
    intent = _intent(payload, actor, **extra_intent)
    replay = _replay(actor, intent)
    if replay:
        return replay
    _assert_month(month.month, business_at)
    change = AttendanceMonthChange(
        month=month,
        actor=actor,
        submitted_at=at,
        business_submitted_at=business_at,
        late=is_late(month.month, business_at),
        kind=kind,
        status="PREVIEW",
        intent=intent,
        idempotency_key=payload["idempotency_key"],
    )
    rows, _, _ = prepare_rows(change, raw_rows)
    duplicate_lines = [str(row.ordinal) for row in rows if "duplicate_employee" in row.errors]
    if duplicate_lines:
        raise HttpError(422, f"第 {'、'.join(duplicate_lines)} 行员工重复，未提交出勤")
    _assert_no_conflict(month, {effective_key(row) for row in rows if not row.errors})
    change.valid_count = sum(not row.errors for row in rows)
    change.error_count = len(rows) - change.valid_count
    change.save()
    for row in rows:
        row.change = change
    AttendanceMonthRow.objects.bulk_create(rows)
    change.confirmed_at = at
    if change.valid_count:
        _publish_or_review(change, at)
    else:
        change.status = "FAILED"
        change.error_code = "no_valid_rows"
        change.finished_at = at
        change.save()
    _audit(actor, change, "attendance.month_submitted")
    return attendance_month_change_detail(actor, change.pk)


@atomic_command
def fill_attendance_month(actor, month_id, data):
    at = timezone.now()
    business_at = attendance_now(real_now=at)
    payload = validated(AttendanceMonthFillInput, data)
    month = _month_lock(month_id)
    _, _, targets = require_month_access(actor, month, submit=True)
    target = targets.get((payload["target_kind"], payload["target_id"]))
    if not target:
        raise PermissionDenied
    from ..attendance_month_queries import target_roster

    roster = {
        item["person_id"]: item
        for item in target_roster(payload["target_kind"], target, month.month, business_at)
        if item.get("person_id")
    }
    raw = []
    for ordinal, item in enumerate(payload["rows"], start=1):
        if (
            set(item) - {"person_id", *EDITABLE}
            or type(item.get("person_id")) is not int
            or item["person_id"] not in roster
        ):
            raise HttpError(422, "填补只能选择当前归集对象人员并填写出勤字段")
        person = roster[item["person_id"]]
        raw.append(
            (
                ordinal,
                {
                    **item,
                    "employee_no": person["employee_no"],
                    "name": person["name"],
                    "project_manager": month.owner_pm.name,
                    "project_code": target.project_code
                    if payload["target_kind"] == "PROJECT"
                    else "",
                    "project_name": target.project_name
                    if payload["target_kind"] == "PROJECT"
                    else target.organization_name,
                },
            )
        )
    return _local_change(
        actor,
        month,
        raw,
        payload,
        kind="ROSTER",
        at=at,
        business_at=business_at,
        extra_intent={"month_id": month.pk},
    )


@atomic_command
def edit_attendance_month_effective(actor, effective_id, data):
    at = timezone.now()
    business_at = attendance_now(real_now=at)
    payload = validated(AttendanceMonthEditInput, data)
    identity = get_object_or_404(AttendanceMonthEffective.objects.only("month_id"), pk=effective_id)
    month = _month_lock(identity.month_id)
    _, _, targets = require_month_access(actor, month, submit=True)
    current = (
        AttendanceMonthEffective.objects.select_for_update()
        .select_related("row", "person")
        .get(pk=effective_id)
    )
    target = targets.get(target_key(current))
    if not target:
        raise PermissionDenied
    intent = _intent(payload, actor, effective_id=current.pk)
    replay = _replay(actor, intent)
    if replay:
        return replay
    if current.version != payload["version"] or current.is_removed:
        raise HttpError(409, "出勤版本已更新或已移除，请刷新")
    if not payload["values"] or set(payload["values"]) - set(EDITABLE):
        raise HttpError(422, "只能修改六个出勤业务字段")
    raw = {
        **current.values,
        **payload["values"],
        "person_id": current.person_id,
        "role": current.row.role,
        "employee_no": current.person.employee_no,
        "name": current.person.name,
        "project_manager": current.row.raw_values.get("project_manager") or month.owner_pm.name,
        "project_code": target.project_code if current.project_id else "",
        "project_name": target.project_name if current.project_id else target.organization_name,
    }
    return _local_change(
        actor,
        month,
        [(1, raw)],
        payload,
        kind="ROW_EDIT",
        at=at,
        business_at=business_at,
        extra_intent={"effective_id": current.pk},
    )


def read_attendance_month_change(change_id):
    from .attendance_month_jobs import read_change

    return read_change(change_id)


def enqueue_attendance_month_change(change_id):
    from .attendance_month_jobs import enqueue_change

    return enqueue_change(change_id)


@atomic_command
def retry_attendance_month_change(actor, change_id, data):
    payload = validated(AttendanceMonthRetryInput, data)
    change = _change_lock(change_id)
    require_month_access(actor, change.month, submit=True)
    retry_intent = _intent(payload, actor)
    if change.source_snapshot.get("retry_intent") == retry_intent:
        return attendance_month_change_detail(actor, change.pk)
    if (
        change.actor_id != actor.pk
        or change.status != "FAILED"
        or change.attempt >= 3
        or change.error_code in SOURCE_CORRECTION_REQUIRED
        or change.version != payload["version"]
    ):
        raise HttpError(409, "该任务不可重试，请重新提交或刷新")
    _assert_no_conflict(change.month, excluding=change.pk)
    change.status = "QUEUED"
    change.dispatch_status = "READY"
    change.dispatch_token = ""
    change.dispatched_at = None
    change.source_snapshot["retry_intent"] = retry_intent
    change.version += 1
    change.save()
    transaction.on_commit(lambda: enqueue_attendance_month_change(change.pk))
    return attendance_month_change_detail(actor, change.pk)
