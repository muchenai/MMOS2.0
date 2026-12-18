"""Idempotent in-app notices, sanitized and authorized again on every read."""

from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from ninja.errors import HttpError

from modules.annotation.project_roles import is_project_operator, operator_filter
from modules.iam.services import output_notification_candidates

from ..models import Project, ProjectOutputNotice, ProjectOutputSyncJob
from .output_access import (
    BYPASS,
    REVIEW,
    dedicated_output_allowed,
    output_authorization,
    output_project_allowed,
    output_review_allowed,
    pa_read_projects,
)
from .output_diagnostics import job_error_message
from .output_queries import pagination
from .output_requests import fresh_actor


def recipient_allowed(actor, project, *, authorization=None):
    snapshot = authorization if authorization is not None else output_authorization(actor)
    person = snapshot["person_id"]
    return (
        is_project_operator(project, person, pa_project_ids=pa_read_projects(actor, snapshot))
        or dedicated_output_allowed(actor, project, REVIEW, authorization=snapshot)
        or dedicated_output_allowed(actor, project, BYPASS, authorization=snapshot)
        or output_review_allowed(actor, project, authorization=snapshot)
    )


def summary(job):
    from .output_sync import SAFE_SOURCE_ERRORS

    return dict(
        project_id=job.project_id,
        project_code=job.project.project_code,
        project_name=job.project.project_name,
        job_id=job.pk,
        date_from=job.date_from.isoformat(),
        date_to=job.date_to.isoformat(),
        status=job.status,
        error_message=job_error_message(job),
        processed_count=job.processed_count,
        error_count=job.error_count,
        updated_count=job.updated_count,
        deleted_count=job.deleted_count,
        error_code=job.error_code
        if job.error_code
        in SAFE_SOURCE_ERRORS
        | {
            "retry_exhausted",
            "permission_denied",
            "incomplete_source",
            "source_unavailable",
            "sync_failed",
            "row_errors",
        }
        else "",
    )


def notify_output_sync(job_id):
    try:
        with transaction.atomic():
            job = (
                ProjectOutputSyncJob.objects.select_for_update()
                .select_related("project")
                .prefetch_related("project__role_assignments")
                .get(pk=job_id)
            )
            if job.status not in {"FAILED", "PARTIAL"} or job.notification_status in {
                "SENT",
                "EXHAUSTED",
            }:
                return {"delivered": 0}
            if job.notification_status != "QUEUED":
                if job.notification_attempt >= 4:
                    job.notification_status = "EXHAUSTED"
                    job.save(update_fields=["notification_status"])
                    return {"delivered": 0}
                job.notification_attempt += 1
            job.notification_status = "DELIVERING"
            job.save(update_fields=["notification_status", "notification_attempt"])
            payload = summary(job)
            delivered = 0
            for candidate in output_notification_candidates():
                if recipient_allowed(None, job.project, authorization=candidate):
                    _, created = ProjectOutputNotice.objects.get_or_create(
                        job=job, recipient_id=candidate["user_id"], defaults={"summary": payload}
                    )
                    delivered += int(created)
            job.notification_status = "SENT"
            job.save(update_fields=["notification_status"])
            return {"delivered": delivered}
    except Exception:
        # Delivery transaction rolls back completely. Sync state is unaffected.
        from django.db.models import Case, F, When

        ProjectOutputSyncJob.objects.filter(pk=job_id).exclude(notification_status="SENT").update(
            notification_status="FAILED",
            notification_attempt=Case(
                When(notification_status="QUEUED", then=F("notification_attempt")),
                default=F("notification_attempt") + 1,
            ),
        )
        return {"delivered": 0}


def output_notice_rows(actor):
    """Current recipient authorization shared by both notification read surfaces."""
    actor = fresh_actor(actor)
    from django.db.models import Q

    snapshot = output_authorization(actor)
    person = snapshot["person_id"]
    own = operator_filter(person)
    permitted = operator_filter(person, pa_project_ids=pa_read_projects(actor, snapshot))
    for code in (REVIEW, BYPASS):
        scope = snapshot["scopes"].get(code, "none")
        if scope == "all":
            permitted |= Q(pk__isnull=False)
        elif scope == "self":
            permitted |= own
        elif scope == "all_except_self":
            permitted |= ~own
    if (
        not snapshot["granular"]
        and snapshot.get("reviewer_eligible")
        and snapshot["scopes"].get("annotation.manage_all_projects") == "all"
    ):
        permitted |= Q(pk__isnull=False)
    # Recheck current IAM scope before counting, paginating or returning notices.
    projects = Project.objects.filter(permitted)
    rows = (
        ProjectOutputNotice.objects.filter(recipient=actor, job__project__in=projects)
        .select_related("job__project")
        .prefetch_related("job__project__role_assignments")
        .order_by("-pk")
    )
    return actor, rows, snapshot


def output_notices(actor, query):
    offset, limit = pagination(query)
    actor, rows, snapshot = output_notice_rows(actor)
    return {
        "count": rows.count(),
        "unread_count": rows.filter(read_at__isnull=True).count(),
        "items": [
            dict(
                id=row.pk,
                summary=row.summary,
                created_at=row.created_at,
                read_at=row.read_at,
                can_view_task=output_project_allowed(
                    actor, row.job.project, authorization=snapshot
                ),
            )
            for row in rows[offset : offset + limit]
        ],
    }


@transaction.atomic
def read_output_notice(actor, notice_id):
    actor = fresh_actor(actor)
    row = (
        ProjectOutputNotice.objects.filter(pk=notice_id, recipient=actor)
        .select_related("job__project")
        .first()
    )
    if row is None or not recipient_allowed(actor, row.job.project):
        raise HttpError(404, "通知不存在")
    if row.read_at is None:
        row.read_at = timezone.now()
        row.save(update_fields=["read_at"])
    return {"ok": True}


def recover_output_notifications(*, stale_seconds=300, limit=100):
    from django.db.models import Q

    from .output_dispatch import enqueue_output_notification

    cutoff = timezone.now() - timedelta(seconds=stale_seconds)
    if (
        type(stale_seconds) is not int
        or stale_seconds < 0
        or type(limit) is not int
        or not 1 <= limit <= 100
    ):
        raise ValueError("Invalid output notification recovery bounds")
    rows = list(
        ProjectOutputSyncJob.objects.filter(
            status__in=("FAILED", "PARTIAL"),
            notification_status__in=("PENDING", "FAILED", "QUEUED"),
            notification_attempt__lt=4,
        )
        .filter(
            Q(notification_dispatched_at__isnull=True) | Q(notification_dispatched_at__lte=cutoff)
        )
        .values_list("pk", flat=True)[:limit]
    )
    for pk in rows:
        transaction.on_commit(
            lambda job_id=pk: enqueue_output_notification(job_id, stale_before=cutoff)
        )
    ProjectOutputSyncJob.objects.filter(notification_attempt__gte=4).exclude(
        notification_status__in=("SENT", "QUEUED")
    ).update(notification_status="EXHAUSTED")
    ProjectOutputSyncJob.objects.filter(
        notification_attempt__gte=4,
        notification_status="QUEUED",
        notification_dispatched_at__lte=cutoff,
    ).update(notification_status="EXHAUSTED")
    return len(rows)
