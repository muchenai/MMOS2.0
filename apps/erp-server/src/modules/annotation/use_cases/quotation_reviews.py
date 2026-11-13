from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.approval.services import (
    current_business_task,
    finish_business_task,
    quotation_task_review_allowed,
    record_business_review,
)
from modules.audit.services import record_business_operation
from modules.iam.services import business_permissions_enabled, project_has_permission
from modules.organization.services import lock_structure_mutation

from ..quotation_schemas import QuotationReview
from .access import manages_projects
from .delivery import _transition
from .quotation_completion import apply_signing, establish_quoted_project
from .quotation_queries import quotation_result
from .quotations import (
    check_quote_version,
    locked_quote,
    quote_snapshot,
    record_quote_event,
    require_eligible,
)


def validate_quotation_review(actor, project, quote, payload, task, *, task_id=None):
    if (
        not business_permissions_enabled() and not manages_projects(actor)
    ) or not project_has_permission(
        actor, "annotation.review_quotation", owner_person_id=project.pm_id
    ):
        raise PermissionDenied
    if quote.submitted_by_id == actor.pk:
        raise PermissionDenied
    check_quote_version(quote, payload["version"])
    require_eligible(project, review=True)
    if quote.status != "SUBMITTED":
        raise HttpError(409, "只有待审核报价可以审核")
    reason = payload["reason"].strip()
    if payload["decision"] == "RETURN" and not reason:
        raise HttpError(422, "退回报价必须填写原因")
    if not task or task.status != "PENDING" or (task_id is not None and task.pk != task_id):
        raise HttpError(409, "审批待办已更新")
    if (
        task.round != quote.round
        or task.instance.object_type != "project_quote"
        or task.round != task.instance.current_round
    ):
        raise HttpError(409, "审批对象或轮次不匹配")
    if not quotation_task_review_allowed(
        actor, task, owner_person_id=project.pm_id, decision=payload["decision"]
    ):
        raise PermissionDenied
    return reason


@transaction.atomic
def quotation_review(actor, quote_id, data, *, task_id=None):
    lock_structure_mutation()
    payload = validated(QuotationReview, data)
    project, quote = locked_quote(actor, quote_id, write=False)
    task = current_business_task(approval_type="PROJECT_QUOTATION", object_id=quote.pk, lock=True)
    reason = validate_quotation_review(actor, project, quote, payload, task, task_id=task_id)
    before = quote_snapshot(quote)
    signing_fields = apply_signing(actor, project, quote, payload)
    quote.status = "SUCCEEDED" if payload["decision"] == "APPROVE" else "RETURNED"
    quote.version += 1
    quote.updated_by = actor
    quote.save(update_fields=["status", "version", "updated_by", "updated_at", *signing_fields])
    now = timezone.now()
    record_business_review(
        approval_type="PROJECT_QUOTATION",
        object_type="project_quote",
        object_id=quote.pk,
        actor_id=actor.pk,
        decision=payload["decision"],
        reason=reason,
        version=quote.version,
        round=quote.round,
        decided_at=now,
    )
    finish_business_task(
        approval_type="PROJECT_QUOTATION",
        object_id=quote.pk,
        actor_id=actor.pk,
        status=payload["decision"],
        at=now,
    )
    record_quote_event(actor, quote, payload["decision"], before=before, reason=reason)
    record_business_operation(
        actor=actor,
        action="quotation.review",
        object_type="project_quote",
        object_id=quote.pk,
        before=before,
        after=quote_snapshot(quote),
        reason=reason,
    )
    if quote.status == "SUCCEEDED":
        establish_quoted_project(actor, project, quote, reason or "报价审核通过")
    else:
        _transition(actor, project, "WAITING_QUOTE", reason, {"quote_id": quote.pk})
    return quotation_result(actor, quote, project)
