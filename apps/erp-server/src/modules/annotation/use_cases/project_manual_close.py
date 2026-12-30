"""Manual closure is a single project transition; billing and acceptance stay independent."""

import hashlib

from django.core.exceptions import PermissionDenied
from django.db import transaction
from ninja.errors import HttpError

from erp_server.business import validated
from modules.approval.services import finish_business_task
from modules.audit.services import record_business_operation
from modules.hr.services import terminate_project_recruitment_requests
from modules.iam.services import active_user

from ..models import (
    ProjectFlowCommand,
    ProjectManualClosure,
    ProjectOutputSyncJob,
    ProjectQuote,
    ProjectWorkItem,
    QuotationAmendment,
)
from ..project_status import MANUAL_CLOSE_SOURCE_STATUSES, ProjectStatus
from ..schemas import ProjectManualClose
from .access import check_version, project_for_actor
from .delivery import _transition
from .output_requests import ACTIVE, APPROVAL_TYPE
from .project_read_authorization import ProjectReadAuthorization
from .quotation_amendments import TYPE as AMENDMENT_TYPE
from .quotation_amendments import audit_amendment
from .quotations import quote_snapshot, record_quote_event


def manual_close_authorized(actor, project, authorization):
    return (
        project.flow_revision >= 7
        and not project.is_legacy
        and authorization.pmo_member
        and authorization.has_permission(
            actor, "annotation.view_project", owner_person_id=project.pm_id
        )
        and authorization.has_permission(
            actor, "annotation.close_project_manually", owner_person_id=project.pm_id
        )
    )


def can_close_manually(actor, project, authorization):
    return project.status in MANUAL_CLOSE_SOURCE_STATUSES and manual_close_authorized(
        actor, project, authorization
    )


def closure_result(closure):
    history = closure.history
    return {
        "from_status": history.from_status,
        "reason": history.reason,
        "closed_at": history.changed_at,
        "closed_by_id": history.changed_by_id,
    }


def _stop_pending_work(actor, project, history):
    def cancel(approval_type, object_id):
        finish_business_task(
            approval_type=approval_type,
            object_id=object_id,
            actor_id=actor.pk,
            status="CANCELLED",
            at=history.changed_at,
        )

    quotes = ProjectQuote.objects.select_for_update().filter(
        project=project, is_legacy=False, status__in=["DRAFT", "SUBMITTED"]
    )
    for quote in quotes:
        before = quote_snapshot(quote)
        quote.status = "TERMINATED"
        quote.version += 1
        quote.updated_by = actor
        quote.save(update_fields=["status", "version", "updated_by", "updated_at"])
        cancel("PROJECT_QUOTATION", quote.pk)
        record_quote_event(actor, quote, "TERMINATE", before=before, reason="项目手动结束")

    amendments = QuotationAmendment.objects.select_for_update().filter(
        project=project, status="SUBMITTED"
    )
    for amendment in amendments:
        amendment.status = "TERMINATED"
        amendment.version += 1
        amendment.review_reason = "项目手动结束"
        amendment.decided_at = history.changed_at
        amendment.save(update_fields=["status", "version", "review_reason", "decided_at"])
        cancel(AMENDMENT_TYPE, amendment.pk)
        audit_amendment(actor, amendment, "TERMINATE")

    # In-flight workers check status, lease and version again under the same project lock.
    jobs = ProjectOutputSyncJob.objects.select_for_update().filter(
        project=project, status__in=ACTIVE
    )
    for job in jobs:
        previous = job.status
        job.status = "CANCELED"
        job.error_code = "project_closed"
        job.finished_at = history.changed_at
        job.lease_token = ""
        job.lease_expires_at = None
        job.version += 1
        job.save(
            update_fields=[
                "status",
                "error_code",
                "finished_at",
                "lease_token",
                "lease_expires_at",
                "version",
            ]
        )
        if previous == "PENDING_APPROVAL":
            cancel(APPROVAL_TYPE, job.pk)
        record_business_operation(
            actor=actor,
            action="output_sync.cancelled",
            object_type="project_output_sync_job",
            object_id=job.pk,
            before={"status": previous},
            after={"status": job.status, "status_history_id": history.pk},
            reason=history.reason,
        )

    work = ProjectWorkItem.objects.select_for_update().filter(
        project=project,
        status="OPEN",
        kind__in=[
            "TRIAL_REVIEW",
            "TRIAL_OUTPUT",
            "OUTPUT_REPAIR",
            "OPERATING_RECONCILE",
            "OPERATING_STAFFING",
        ],
    )
    for item in work:
        item.status = "RETIRED"
        item.completed_at = history.changed_at
        item.evidence = {**item.evidence, "status_history_id": history.pk}
        item.save(update_fields=["status", "completed_at", "evidence"])

    return {
        "quotes": len(quotes),
        "amendments": len(amendments),
        "output_sync": len(jobs),
        "work_items": len(work),
        "recruitment": terminate_project_recruitment_requests(
            project_id=project.pk, manual_close_actor=actor
        ),
    }


@transaction.atomic
def close_project_manually(actor, project_id, data):
    payload = validated(ProjectManualClose, data)
    actor = active_user(actor, exclude_authorities=False)
    if actor is None:
        raise PermissionDenied
    project = project_for_actor(actor, project_id, lock=True)
    authorization = ProjectReadAuthorization(actor, check_trial_role=True)
    if not manual_close_authorized(actor, project, authorization):
        raise PermissionDenied
    reason = payload["reason"]
    if not reason:
        raise HttpError(422, "请填写结束原因")
    digest = hashlib.sha256(reason.encode()).hexdigest()
    key = {
        "project": project,
        "actor": actor,
        "operation": "MANUAL_CLOSE",
        "key": payload["idempotency_key"],
    }
    command = ProjectFlowCommand.objects.filter(**key).first()
    if command:
        if command.payload_hash != digest:
            raise HttpError(409, "请求标识已用于其他结束操作")
        closure = project.manual_closure
    else:
        if project.status not in MANUAL_CLOSE_SOURCE_STATUSES:
            raise HttpError(409, "当前项目状态不允许手动结束")
        check_version(project, payload["version"])
        history = _transition(
            actor, project, ProjectStatus.CLOSED, reason, {"trigger": "manual_close"}
        )
        closure = ProjectManualClosure.objects.create(project=project, history=history)
        closure.terminated = _stop_pending_work(actor, project, history)
        closure.save(update_fields=["terminated"])
        ProjectFlowCommand.objects.create(**key, payload_hash=digest)
    return {
        "project_status": project.status,
        "project_version": project.version,
        "closure": closure_result(closure),
        "terminated": closure.terminated,
    }
