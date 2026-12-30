"""Immutable requests and fixed one-node approval; no external reads before review."""

from datetime import timedelta
from zoneinfo import ZoneInfo

from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.annotation.project_roles import operator_filter
from modules.approval import services as approvals
from modules.audit.services import record_business_operation
from modules.iam.services import active_user, user_display_names

from ..models import Project, ProjectOutputConfiguration, ProjectOutputSyncJob
from ..output_schemas import OutputSyncInput, OutputSyncReview
from .output_access import (
    BYPASS,
    dedicated_output_allowed,
    output_fact_project,
    output_review_allowed,
)
from .output_queries import job_result
from .output_sources import _state

APPROVAL_TYPE = "PROJECT_OUTPUT_BACKFILL"
OBJECT_TYPE = "project_output_sync_job"
ACTIVE = ("PENDING_APPROVAL", "QUEUED", "RUNNING")
SHANGHAI = ZoneInfo("Asia/Shanghai")


def today():
    return timezone.now().astimezone(SHANGHAI).date()


def fresh_actor(actor):
    fresh = active_user(getattr(actor, "pk", None), exclude_authorities=False)
    if not fresh:
        raise PermissionDenied
    return fresh


def request_result(job):
    return job_result(job, user_display_names([job.actor_id]))


@transaction.atomic
def request_output_sync(actor, project_id, data):
    actor = fresh_actor(actor)
    payload = validated(OutputSyncInput, data)
    project = output_fact_project(actor, project_id, sync=True, lock=True)
    intent = dict(
        project_id=project.pk,
        actor_id=actor.pk,
        source_version=payload["version"],
        date_from=payload["date_from"].isoformat(),
        date_to=payload["date_to"].isoformat(),
        reason=payload["reason"].strip(),
    )
    previous = (
        ProjectOutputSyncJob.objects.filter(idempotency_key=payload["idempotency_key"])
        .select_related("project")
        .first()
    )
    if previous:
        if previous.request_intent != intent:
            raise HttpError(409, "幂等键已用于其他同步请求")
        if previous.authority_mode == "BYPASS" and not dedicated_output_allowed(
            actor, project, BYPASS
        ):
            raise PermissionDenied
        return request_result(previous)
    if project.status == "CLOSED" and hasattr(project, "manual_closure"):
        raise HttpError(409, "项目已手动结束，不能同步产出")
    classified_at = timezone.now()
    classified_day = classified_at.astimezone(SHANGHAI).date()
    if payload["date_from"] > payload["date_to"] or payload["date_to"] > classified_day:
        raise HttpError(422, "同步日期范围无效或包含未来日期")
    config = ProjectOutputConfiguration.objects.filter(project=project).first()
    if not config or config.version != payload["version"]:
        raise HttpError(409, "产出配置已更新，请刷新重试")
    if config.source_status != "CONFIGURED" or not config.validated_at:
        raise HttpError(409, "请先配置并校验产出来源")
    if config.sync_effective_from and payload["date_from"] < config.sync_effective_from:
        raise HttpError(422, "同步开始日期不能早于映射配置生效日期")
    if ProjectOutputSyncJob.objects.filter(project=project, status__in=ACTIVE).exists():
        raise HttpError(409, "项目已有待审核或执行中的同步请求")
    old = payload["date_from"] < classified_day - timedelta(days=14)
    mode = (
        "BYPASS"
        if old and dedicated_output_allowed(actor, project, BYPASS)
        else "APPROVAL"
        if old
        else "RECENT"
    )
    try:
        with transaction.atomic():
            job = ProjectOutputSyncJob.objects.create(
                project=project,
                actor=actor,
                trigger="BACKFILL" if old else "MANUAL",
                status="PENDING_APPROVAL" if mode == "APPROVAL" else "QUEUED",
                date_from=payload["date_from"],
                date_to=payload["date_to"],
                source_version=config.version,
                logical_source_id=config.logical_source_id,
                frozen_source=_state(config),
                idempotency_key=payload["idempotency_key"],
                request_intent=intent,
                authority_mode=mode,
            )
    except IntegrityError:
        raise HttpError(409, "同步请求冲突，请刷新重试") from None
    # auto_now_add samples its own clock; align audit time with the frozen cutoff.
    job.requested_at = classified_at
    job.save(update_fields=["requested_at"])
    if mode == "APPROVAL":
        task = approvals.open_business_task(
            approval_type=APPROVAL_TYPE,
            object_type=OBJECT_TYPE,
            object_id=job.pk,
            initiator_id=actor.pk,
            round=1,
            snapshot=dict(
                request_id=job.pk,
                project_id=project.pk,
                project_code=project.project_code,
                project_name=project.project_name,
                source_version=config.version,
                logical_source_id=config.logical_source_id,
                date_from=job.date_from.isoformat(),
                date_to=job.date_to.isoformat(),
                reason=intent["reason"],
                version=job.version,
            ),
        )
        job.approval_instance_id = task.instance_id
        job.save(update_fields=["approval_instance"])
    else:
        from .output_dispatch import enqueue_output_sync

        transaction.on_commit(lambda: enqueue_output_sync(job.pk))
    record_business_operation(
        actor=actor,
        action="output_sync.request",
        object_type=OBJECT_TYPE,
        object_id=job.pk,
        before={},
        after={**intent, "authority_mode": mode, "status": job.status},
        reason=intent["reason"],
    )
    return request_result(job)


@transaction.atomic
def review_output_sync(actor, request_id, data, *, task_id=None):
    actor = fresh_actor(actor)
    payload = validated(OutputSyncReview, data)
    initial = get_object_or_404(ProjectOutputSyncJob, pk=request_id)
    project = Project.objects.select_for_update().get(pk=initial.project_id)
    job = (
        ProjectOutputSyncJob.objects.select_for_update()
        .select_related("project")
        .get(pk=request_id)
    )
    if job.actor_id == actor.pk or not output_review_allowed(actor, project):
        raise PermissionDenied
    if job.version != payload["version"] or job.status != "PENDING_APPROVAL":
        raise HttpError(409, "补采申请已更新，请刷新重试")
    reason = payload["reason"].strip()
    if payload["decision"] == "RETURN" and not reason:
        raise HttpError(422, "驳回必须填写原因")
    task = approvals.current_business_task(approval_type=APPROVAL_TYPE, object_id=job.pk, lock=True)
    if (
        not task
        or task.status != "PENDING"
        or task.instance_id != job.approval_instance_id
        or task_id is not None
        and task.pk != task_id
    ):
        raise HttpError(409, "审批待办已更新")
    from .output_sync import source_current

    if not source_current(job, ProjectOutputConfiguration.objects.filter(project=project).first()):
        raise HttpError(409, "产出来源已更新")
    job.status = "QUEUED" if payload["decision"] == "APPROVE" else "REJECTED"
    job.version += 1
    job.finished_at = timezone.now() if job.status == "REJECTED" else None
    job.save(update_fields=["status", "version", "finished_at"])
    approvals.record_business_review(
        approval_type=APPROVAL_TYPE,
        object_type=OBJECT_TYPE,
        object_id=job.pk,
        actor_id=actor.pk,
        decision=payload["decision"],
        reason=reason,
        version=job.version,
        round=1,
        decided_at=timezone.now(),
    )
    approvals.finish_business_task(
        approval_type=APPROVAL_TYPE,
        object_id=job.pk,
        actor_id=actor.pk,
        status=payload["decision"],
        at=timezone.now(),
    )
    record_business_operation(
        actor=actor,
        action="output_sync.review",
        object_type=OBJECT_TYPE,
        object_id=job.pk,
        before={"status": "PENDING_APPROVAL"},
        after={"status": job.status, "version": job.version},
        reason=reason,
    )
    if job.status == "QUEUED":
        from .output_dispatch import enqueue_output_sync

        transaction.on_commit(lambda: enqueue_output_sync(job.pk))
    return request_result(job)


@transaction.atomic
def cancel_unstarted_output_sync(project_id, *, actor_id=None):
    Project.objects.select_for_update(no_key=True).get(pk=project_id)
    jobs = ProjectOutputSyncJob.objects.select_for_update().filter(
        project_id=project_id, status__in=("QUEUED", "PENDING_APPROVAL"), started_at__isnull=True
    )
    for job in jobs:
        job.status = "CANCELED"
        job.error_code = "source_changed"
        job.finished_at = timezone.now()
        job.version += 1
        job.save(update_fields=["status", "error_code", "finished_at", "version"])
        if job.approval_instance_id:
            approvals.finish_business_task(
                approval_type=APPROVAL_TYPE,
                object_id=job.pk,
                actor_id=actor_id,
                status="CANCELED",
                at=timezone.now(),
            )


def authorize_execution(job):
    if job.authority_mode == "BYPASS":
        if not job.actor_id or not dedicated_output_allowed(job.actor, job.project, BYPASS):
            raise PermissionDenied
    elif job.authority_mode == "APPROVAL":
        task = approvals.current_business_task(approval_type=APPROVAL_TYPE, object_id=job.pk)
        snapshot = task.details.get("snapshot", {}) if task else {}
        if (
            not task
            or task.instance_id != job.approval_instance_id
            or task.status != "APPROVE"
            or task.instance.status != "APPROVE"
            or task.initiator_id != job.actor_id
            or any(
                snapshot.get(key) != value
                for key, value in {
                    "project_id": job.project_id,
                    "source_version": job.source_version,
                    "logical_source_id": job.logical_source_id,
                    "date_from": job.date_from.isoformat(),
                    "date_to": job.date_to.isoformat(),
                }.items()
            )
        ):
            raise PermissionDenied


def output_backfill_task_scope(actor, *, review=False, history=False, authorization=None):

    from .output_access import REVIEW, output_authorization, output_scope, pa_read_projects

    # Approval's read projection already reloaded this actor in the same call.
    current = authorization.get("actor") if authorization is not None else None
    actor = current if current is not None and current.pk == actor.pk else fresh_actor(actor)
    snapshot = authorization if authorization is not None else output_authorization(actor)
    jobs = ProjectOutputSyncJob.objects.filter(authority_mode="APPROVAL")
    person = snapshot["person_id"]
    if review:
        scope = snapshot["scopes"].get(REVIEW, "none")
        if (
            scope == "none"
            and not snapshot["granular"]
            and snapshot.get("reviewer_eligible")
            and snapshot["scopes"].get("annotation.manage_all_projects") == "all"
        ):
            scope = "all"
        scopes = [scope]
        jobs = jobs.exclude(actor=actor)
    elif history:
        # Shared history needs current output read access. A sync grant alone is insufficient.
        scopes = [output_scope(actor, authorization=snapshot)[0]]
    else:
        # An initiator may read their own sanitized receipt through either grant;
        # this does not authorize output facts or the job's raw row errors.
        scopes = [
            output_scope(actor, sync=sync, authorization=snapshot)[0] for sync in (False, True)
        ]
        jobs = jobs.filter(actor=actor)
    own = operator_filter(person, "project__")
    visible = Q(pk__in=[])
    for index, scope in enumerate(scopes):
        if scope == "all":
            visible |= Q(pk__isnull=False)
        elif scope == "self":
            visible |= (
                operator_filter(
                    person, "project__", pa_project_ids=pa_read_projects(actor, snapshot)
                )
                if not review and index == 0
                else own
            )
        elif scope == "all_except_self":
            visible |= ~own
    return jobs.filter(visible).values("pk")


def output_backfill_request_detail(actor, request_id):
    job = get_object_or_404(
        ProjectOutputSyncJob.objects.select_related("project"),
        pk=request_id,
        authority_mode="APPROVAL",
    )
    if (
        not output_backfill_task_scope(actor, review=True).filter(pk=request_id).exists()
        and not output_backfill_task_scope(actor).filter(pk=request_id).exists()
    ):
        raise PermissionDenied
    return request_result(job)
