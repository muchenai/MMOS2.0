"""Atomic weekly facts with idempotent creation and separate optimistic comment version."""

import hashlib
import json

from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError
from pydantic import ValidationError

from erp_server.business import validated
from modules.audit.services import record_business_operation

from ...models import OperatingReportEvent, OperatingWeeklyReport
from ...operations_schemas import (
    OperatingCommentUpdate,
    OperatingReportCreate,
    OperatingReportUpdate,
)
from .access import authorization, can_comment, current_week, require_project
from .report_queries import FIELD_NAMES, report_result, scoped_reports
from .week_scope import project_week_scope


def record_failure(actor, *, operation, reason_code, project_id=None, report_id=None):
    if not getattr(actor, "pk", None):
        return
    project_id = project_id if type(project_id) is int and 0 < project_id < 2**63 else None
    report_id = report_id if type(report_id) is int and 0 < report_id < 2**63 else None
    record_business_operation(
        actor=actor,
        action="operating_report.failed",
        object_type="operating_report_attempt",
        object_id=report_id or project_id or 0,
        after={
            "operation": operation,
            "reason_code": reason_code,
            "project_id": project_id,
            "report_id": report_id,
        },
    )


def audited_command(actor, data, *, command, operation, report_id=None):
    """Record safe failure metadata after the command's transaction has rolled back."""
    try:
        return command(actor, data) if report_id is None else command(actor, report_id, data)
    except (HttpError, PermissionDenied, Http404) as error:
        status = (
            error.status_code
            if isinstance(error, HttpError)
            else 403
            if isinstance(error, PermissionDenied)
            else 404
        )
        reason = {
            422: "VALIDATION_FAILED",
            403: "PERMISSION_DENIED",
            404: "NOT_FOUND_OR_FORBIDDEN",
            409: "VERSION_OR_IDEMPOTENCY_CONFLICT",
        }.get(status)
        if reason:
            record_failure(
                actor,
                operation=operation,
                reason_code=reason,
                report_id=report_id,
                project_id=data.get("project_id")
                if report_id is None and isinstance(data, dict)
                else None,
            )
        raise


def _recalculate(report_id):
    from ... import services

    hook = getattr(services, "schedule_operating_report_recalculation", None)
    if callable(hook):
        hook(report_id)


def _event(actor, report, action, changed_fields):
    OperatingReportEvent.objects.create(
        report=report,
        actor=actor,
        action=action,
        version=report.version,
        comment_version=report.comment_version,
        changed_fields=sorted(changed_fields),
    )
    record_business_operation(
        actor=actor,
        action="operating_report." + action,
        object_type="operating_report",
        object_id=report.pk,
        after={
            "project_id": report.project_id,
            "week_start": report.week_start,
            "version": report.version,
            "comment_version": report.comment_version,
            "changed_fields": sorted(changed_fields),
        },
    )
    if action != "commented":
        from .work_items import sync_operating_work_item

        sync_operating_work_item(report)


@transaction.atomic
def create(actor, data):
    data = validated(OperatingReportCreate, data)
    auth = authorization(actor)
    project = require_project(actor, data["project_id"], write=True, auth=auth, lock=True)
    digest_data = {
        key: value for key, value in data.items() if key != "week_start" or value is not None
    }
    digest = hashlib.sha256(
        json.dumps(digest_data, sort_keys=True, ensure_ascii=False, default=str).encode()
    ).hexdigest()
    existing = OperatingWeeklyReport.objects.filter(
        created_by=actor, idempotency_key=data["idempotency_key"]
    ).first()
    if existing:
        if existing.request_digest != digest:
            raise HttpError(409, "幂等键已用于其他提交")
        return report_result(actor, existing, auth=auth)
    current, _ = current_week()
    week_start = data.get("week_start") or current
    if week_start.weekday() != 4 or week_start > current:
        raise HttpError(422, "请选择当前或历史业务周的周五")
    if not project_week_scope(project, week_start).required:
        raise HttpError(422, "该项目在所选业务周没有当前来源的明细记录，请先核对来源")
    if OperatingWeeklyReport.objects.filter(project=project, week_start=week_start).exists():
        raise HttpError(409, "项目本周已有周报，请打开已有记录修改")
    try:
        with transaction.atomic():
            report = OperatingWeeklyReport.objects.create(
                project=project,
                week_start=week_start,
                first_submitted_at=timezone.now(),
                created_by=actor,
                idempotency_key=data["idempotency_key"],
                request_digest=digest,
                **{name: data[name] for name in FIELD_NAMES},
            )
    except IntegrityError:
        raise HttpError(409, "周报或幂等键已存在，请重新读取") from None
    _event(actor, report, "created", FIELD_NAMES)
    transaction.on_commit(lambda: _recalculate(report.pk))
    return report_result(actor, report, auth=auth)


def _locked_report(actor, report_id, auth):
    # Match create's project-first order; recheck ownership after the lock.
    initial = get_object_or_404(scoped_reports(actor, auth=auth), pk=report_id)
    project = require_project(
        actor, initial.project_id, auth=auth, lock=True, member_actions=("weekly_read",)
    )
    report = OperatingWeeklyReport.objects.select_for_update().get(pk=report_id)
    report.project = project
    return report


@transaction.atomic
def update(actor, report_id, data):
    try:
        data = OperatingReportUpdate.model_validate(data).model_dump(exclude_unset=True)
    except ValidationError:
        raise HttpError(422, "字段值不合法") from None
    auth = authorization(actor)
    report = _locked_report(actor, report_id, auth)
    require_project(
        actor, report.project_id, write=True, auth=auth, member_actions=("weekly_read",)
    )
    if report.version != data.pop("version"):
        raise HttpError(409, "周报已被修改，请重新读取并保留本地修改")
    changed = [name for name, value in data.items() if getattr(report, name) != value]
    if not changed:
        return report_result(actor, report, auth=auth)
    for name in changed:
        setattr(report, name, data[name])
    report.version += 1
    report.desired_version += 1
    report.calculation_status = "PENDING"
    report.error_code = ""
    report.save(
        update_fields=[
            *changed,
            "version",
            "desired_version",
            "calculation_status",
            "error_code",
            "updated_at",
        ]
    )
    _event(actor, report, "updated", changed)
    transaction.on_commit(lambda: _recalculate(report.pk))
    return report_result(actor, report, auth=auth)


@transaction.atomic
def comment(actor, report_id, data):
    data = validated(OperatingCommentUpdate, data)
    auth = authorization(actor)
    report = _locked_report(actor, report_id, auth)
    if not can_comment(auth, report.project):
        raise PermissionDenied
    if report.comment_version != data["version"]:
        raise HttpError(409, "批注已被修改，请重新读取")
    if report.pmo_comment == data["comment"]:
        return report_result(actor, report, auth=auth)
    report.pmo_comment = data["comment"]
    report.comment_version += 1
    report.save(update_fields=["pmo_comment", "comment_version", "updated_at"])
    _event(actor, report, "commented", ["pmo_comment"])
    return report_result(actor, report, auth=auth)
