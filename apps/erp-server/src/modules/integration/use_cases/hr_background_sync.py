"""Async Celery orchestration and status polling for long-running HR Feishu syncs."""

from datetime import timedelta

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404
from django.utils import timezone
from ninja.errors import HttpError

from ..models import HrBackgroundSyncJob

ACTIVE_DEDUP_WINDOW = timedelta(minutes=15)


def _enqueue(job_id: int) -> None:
    from ..tasks import run_hr_background_sync_task

    transaction.on_commit(
        lambda: run_hr_background_sync_task.apply_async(args=[job_id], retry=False),
        robust=True,
    )


def _require_personnel_sync_access(actor) -> None:
    from modules.hr.services import require_people_admin
    from modules.iam.services import business_permissions_enabled, business_read_scope

    if business_permissions_enabled():
        business_read_scope(actor, "hr.view_people")
    else:
        require_people_admin(actor)


def _require_offer_sync_access(actor) -> None:
    from modules.hr.use_cases.onboarding_access import (
        permits_material_review,
        permits_offer_material_issuance,
    )

    if not (permits_material_review(actor) or permits_offer_material_issuance(actor)):
        raise PermissionDenied


def _create_or_reuse_job(kind: str, actor) -> tuple[HrBackgroundSyncJob, bool]:
    cutoff = timezone.now() - ACTIVE_DEDUP_WINDOW
    with transaction.atomic():
        existing = (
            HrBackgroundSyncJob.objects.select_for_update()
            .filter(
                kind=kind,
                state__in=[HrBackgroundSyncJob.State.PENDING, HrBackgroundSyncJob.State.RUNNING],
                created_at__gte=cutoff,
            )
            .order_by("-pk")
            .first()
        )
        if existing is not None:
            return existing, False
        job = HrBackgroundSyncJob.objects.create(
            kind=kind,
            state=HrBackgroundSyncJob.State.PENDING,
            requested_by_id=getattr(actor, "pk", None),
        )
        _enqueue(job.pk)
        return job, True


def _format_personnel_status(job: HrBackgroundSyncJob) -> dict:
    summary = job.summary if isinstance(job.summary, dict) else {}
    state_map = {
        HrBackgroundSyncJob.State.PENDING: "queued",
        HrBackgroundSyncJob.State.RUNNING: "running",
        HrBackgroundSyncJob.State.SUCCEEDED: summary.get("state", "completed"),
        HrBackgroundSyncJob.State.FAILED: "failed",
    }
    return {
        "job_id": job.pk,
        "state": state_map.get(job.state, "failed"),
        "total_people": int(summary.get("total_people") or 0),
        "source_records": int(summary.get("source_records") or 0),
        "synced": int(summary.get("synced") or 0),
        "unmatched": int(summary.get("unmatched") or 0),
        "ambiguous": int(summary.get("ambiguous") or 0),
        "synced_at": summary.get("synced_at") or job.completed_at,
        "error_message": job.error_message or None,
    }


def _format_offer_status(job: HrBackgroundSyncJob) -> dict:
    summary = job.summary if isinstance(job.summary, dict) else {}
    state_map = {
        HrBackgroundSyncJob.State.PENDING: "queued",
        HrBackgroundSyncJob.State.RUNNING: "running",
        HrBackgroundSyncJob.State.SUCCEEDED: "completed",
        HrBackgroundSyncJob.State.FAILED: "failed",
    }
    return {
        "job_id": job.pk,
        "state": state_map.get(job.state, "failed"),
        "synced": int(summary.get("synced") or 0),
        "needs_review": int(summary.get("needs_review") or 0),
        "deactivated": int(summary.get("deactivated") or 0),
        "error_message": job.error_message or None,
    }


def request_personnel_source_sync(actor) -> dict:
    from modules.audit.services import record_business_operation

    _require_personnel_sync_access(actor)
    config = settings.FEISHU_PERSONNEL_SOURCE
    if not config or not config.get("fields"):
        raise HttpError(409, "尚未配置飞书人员主库来源映射")
    job, created = _create_or_reuse_job(HrBackgroundSyncJob.Kind.PERSONNEL_SOURCE, actor)
    if created:
        record_business_operation(
            actor=actor,
            action="personnel_source.sync_queued",
            object_type="hr_background_sync_job",
            object_id=job.pk,
            after={"kind": job.kind, "job_id": job.pk},
        )
    return _format_personnel_status(job)


def get_personnel_source_sync_status(actor, job_id: int) -> dict:
    _require_personnel_sync_access(actor)
    job = HrBackgroundSyncJob.objects.filter(
        pk=job_id, kind=HrBackgroundSyncJob.Kind.PERSONNEL_SOURCE
    ).first()
    if job is None:
        raise Http404
    return _format_personnel_status(job)


def request_onboarding_offer_sync(actor) -> dict:
    from modules.audit.services import record_business_operation

    _require_offer_sync_access(actor)
    if not settings.FEISHU_ONBOARDING_OFFER_SOURCE:
        raise HttpError(409, "当前环境未配置飞书 Offer 源表")
    job, created = _create_or_reuse_job(HrBackgroundSyncJob.Kind.ONBOARDING_OFFER, actor)
    if created:
        record_business_operation(
            actor=actor,
            action="onboarding_offer_source.sync_queued",
            object_type="hr_background_sync_job",
            object_id=job.pk,
            after={"kind": job.kind, "job_id": job.pk},
        )
    return _format_offer_status(job)


def get_onboarding_offer_sync_status(actor, job_id: int) -> dict:
    _require_offer_sync_access(actor)
    job = HrBackgroundSyncJob.objects.filter(
        pk=job_id, kind=HrBackgroundSyncJob.Kind.ONBOARDING_OFFER
    ).first()
    if job is None:
        raise Http404
    return _format_offer_status(job)


def run_hr_background_sync(job_id: int) -> dict | None:
    from modules.iam.models import User

    from .onboarding_offer_sync import sync_onboarding_offer_sources
    from .personnel_source import sync_all_personnel_sources

    with transaction.atomic():
        job = HrBackgroundSyncJob.objects.select_for_update().filter(pk=job_id).first()
        if job is None or job.state != HrBackgroundSyncJob.State.PENDING:
            return None
        job.state = HrBackgroundSyncJob.State.RUNNING
        job.started_at = timezone.now()
        job.save(update_fields=["state", "started_at", "updated_at"])

    actor = User.objects.filter(pk=job.requested_by_id).first() if job.requested_by_id else None
    try:
        if job.kind == HrBackgroundSyncJob.Kind.PERSONNEL_SOURCE:
            result = sync_all_personnel_sources(actor)
            serialized = {
                **result,
                "synced_at": result["synced_at"].isoformat() if result.get("synced_at") else None,
            }
            succeeded = result.get("state") == "completed"
            error_msg = "" if succeeded else f"人员资料同步状态：{result.get('state', 'failed')}"
        elif job.kind == HrBackgroundSyncJob.Kind.ONBOARDING_OFFER:
            result = sync_onboarding_offer_sources(check_only=False)
            state = result.get("state")
            if state == "busy":
                error_msg = "飞书 Offer 源表同步正在进行中，请稍后重试"
                succeeded = False
            elif state == "unconfigured":
                error_msg = "当前环境未配置飞书 Offer 源表"
                succeeded = False
            else:
                succeeded = True
                error_msg = ""
            serialized = result
        else:
            succeeded = False
            serialized = {}
            error_msg = "不支持的同步任务类型"
    except HttpError as exc:
        succeeded = False
        serialized = {}
        error_msg = str(exc.message)[:256]
    except Exception as exc:
        succeeded = False
        serialized = {}
        error_msg = (str(exc) or type(exc).__name__)[:256]

    HrBackgroundSyncJob.objects.filter(pk=job_id).update(
        state=HrBackgroundSyncJob.State.SUCCEEDED
        if succeeded
        else HrBackgroundSyncJob.State.FAILED,
        summary=serialized,
        error_message=error_msg,
        completed_at=timezone.now(),
        updated_at=timezone.now(),
    )
    return serialized
