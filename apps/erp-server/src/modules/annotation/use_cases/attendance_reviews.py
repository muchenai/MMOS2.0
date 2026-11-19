"""Fixed HR approval of frozen attendance candidates."""

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.annotation.project_roles import operator_filter
from modules.approval import services as approvals
from modules.audit.services import record_business_operation

from ..attendance_access import REVIEW, SUBMIT, VIEW, allowed, attendance_self_filter, authorization
from ..attendance_queries import detail_result, pagination, row_results, submission_result
from ..attendance_schemas import AttendanceReviewInput
from ..models import MonthlyAttendanceSubmission
from .monthly_attendance import _apply_rows, _lock_submission

APPROVAL_TYPE = "PROJECT_MONTHLY_ATTENDANCE"
OBJECT_TYPE = "monthly_attendance_submission"


def open_attendance_review(s):
    approvals.open_business_task(
        approval_type=APPROVAL_TYPE,
        object_type=OBJECT_TYPE,
        object_id=s.pk,
        initiator_id=s.actor_id,
        round=1,
        snapshot={
            "project_id": s.project_id,
            "project_name": s.source_snapshot["project_name"],
            "month": s.month.strftime("%Y-%m"),
            "version": s.version,
        },
    )


def monthly_attendance_task_scope(actor, *, review=False, authorization_snapshot=None):
    actor, scopes, person = authorization_snapshot or authorization(actor)
    if authorization_snapshot is not None and not review and scopes.get(VIEW) == "self":
        from modules.iam.services import business_permissions_enabled

        from ..attendance_access import attendance_read_scopes

        scopes = attendance_read_scopes(actor, scopes, granular=business_permissions_enabled())
    own = operator_filter(person, "project__")

    def scope_filter(code):
        scope = scopes.get(code, "none")
        if scope == "all":
            return Q(pk__isnull=False)
        if scope == "self":
            return attendance_self_filter(scopes, person, code, "project__")
        if scope == "all_except_self":
            return ~own
        return Q(pk__in=[])

    query = MonthlyAttendanceSubmission.objects.all()
    if review:
        query = query.exclude(actor=actor).filter(scope_filter(REVIEW))
    else:
        query = query.filter(actor=actor).filter(scope_filter(VIEW) | scope_filter(SUBMIT))
    return query.values("pk")


def _review_request(actor, submission_id, *, allow_metadata_only=False):
    s = get_object_or_404(
        MonthlyAttendanceSubmission.objects.select_related("project"), pk=submission_id
    )
    auth = authorization(actor)
    actor, scopes, person = auth
    task = approvals.current_business_task(approval_type=APPROVAL_TYPE, object_id=s.pk)
    if not (
        task and s.actor_id != actor.pk and allowed(s.project, scopes, person, REVIEW)
    ) and not allowed(s.project, scopes, person, VIEW):
        if (
            allow_metadata_only
            and s.actor_id == actor.pk
            and allowed(s.project, scopes, person, SUBMIT)
        ):
            return None, auth
        raise PermissionDenied
    return s, auth


def attendance_review_request_detail(actor, submission_id, *, allow_metadata_only=False):
    s, auth = _review_request(actor, submission_id, allow_metadata_only=allow_metadata_only)
    return detail_result(actor, s, auth=auth) if s else None


def attendance_review_request_rows(actor, submission_id, query):
    s, auth = _review_request(actor, submission_id)
    offset, limit = pagination(query)
    rows = s.rows.select_related("submission__project").order_by("ordinal")
    if query.get("errors_only"):
        rows = rows.exclude(errors=[])
    return {
        "count": rows.count(),
        "items": row_results(actor, rows[offset : offset + limit], auth=auth),
    }


@transaction.atomic
def review_monthly_attendance(actor, submission_id, data, *, task_id=None):
    payload = validated(AttendanceReviewInput, data)
    s = _lock_submission(submission_id)
    actor, scopes, person = authorization(actor)
    if s.actor_id == actor.pk or not allowed(s.project, scopes, person, REVIEW):
        raise PermissionDenied
    intent = {**payload, "idempotency_key": str(payload["idempotency_key"]), "actor_id": actor.pk}
    if s.review_intent:
        if s.review_intent == intent:
            return submission_result(s)
        raise HttpError(409, "审批结果已确定，请刷新")
    if (
        s.version != payload["version"]
        or s.approval_status != "PENDING_REVIEW"
        or s.read_status not in {"SUCCEEDED", "PARTIAL"}
    ):
        raise HttpError(409, "出勤申请已更新，请刷新")
    reason = payload["reason"].strip()
    if payload["decision"] == "RETURN" and not reason:
        raise HttpError(422, "驳回必须填写原因")
    task = approvals.current_business_task(approval_type=APPROVAL_TYPE, object_id=s.pk, lock=True)
    if not task or task.status != "PENDING" or task_id is not None and task.pk != task_id:
        raise HttpError(409, "审批待办已更新")
    at = timezone.now()
    if payload["decision"] == "APPROVE":
        _apply_rows(s, list(s.rows.order_by("ordinal")), at)
    s.approval_status = "APPROVED" if payload["decision"] == "APPROVE" else "REJECTED"
    s.version += 1
    s.review_intent = intent
    s.reviewer = actor
    s.reviewed_at = at
    s.review_reason = reason
    s.save(
        update_fields=[
            "approval_status",
            "version",
            "review_intent",
            "reviewer",
            "reviewed_at",
            "review_reason",
        ]
    )
    approvals.record_business_review(
        approval_type=APPROVAL_TYPE,
        object_type=OBJECT_TYPE,
        object_id=s.pk,
        actor_id=actor.pk,
        decision=payload["decision"],
        reason=reason,
        version=s.version,
        round=1,
        decided_at=at,
    )
    approvals.finish_business_task(
        approval_type=APPROVAL_TYPE,
        object_id=s.pk,
        actor_id=actor.pk,
        status=payload["decision"],
        at=at,
    )
    record_business_operation(
        actor=actor,
        action="monthly_attendance.review",
        object_type=OBJECT_TYPE,
        object_id=s.pk,
        before={"approval_status": "PENDING_REVIEW"},
        after={"approval_status": s.approval_status, "version": s.version},
        reason=reason,
    )
    return submission_result(s)
