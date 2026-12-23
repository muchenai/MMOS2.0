"""Async Celery orchestration and status polling for long-running HR Feishu syncs."""

from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.http import Http404
from django.utils import timezone
from ninja.errors import HttpError

from ..models import HrBackgroundSyncJob

ACTIVE_DEDUP_WINDOW = timedelta(minutes=15)
PENDING_STALE_TIMEOUT = timedelta(minutes=3)
RUNNING_STALE_TIMEOUT = timedelta(minutes=10)
_SCOPE_KEY_FIELD = "_scope_key"


def _mark_enqueue_failed(job_id: int, reason: str) -> None:
    now = timezone.now()
    HrBackgroundSyncJob.objects.filter(pk=job_id, state=HrBackgroundSyncJob.State.PENDING).update(
        state=HrBackgroundSyncJob.State.FAILED,
        error_message=reason[:256],
        completed_at=now,
        updated_at=now,
    )


def _enqueue(job_id: int) -> None:
    from ..tasks import run_hr_background_sync_task

    def _dispatch() -> None:
        try:
            run_hr_background_sync_task.apply_async(args=[job_id], retry=False)
        except Exception as exc:
            _mark_enqueue_failed(
                job_id,
                f"后台同步任务投递失败（{type(exc).__name__}），请重试",
            )

    transaction.on_commit(_dispatch, robust=True)


def _personnel_sync_scope_key(actor) -> str:
    """校验人员同步权限并返回范围隔离键：全范围共用 'all'，局部权限按触发人隔离。"""
    from modules.hr.services import require_people_admin
    from modules.iam.services import business_permissions_enabled, business_read_scope

    from .approval_display_access import full_scope

    if business_permissions_enabled():
        scope = business_read_scope(actor, "hr.view_people")
        if full_scope(scope):
            return "all"
        return f"user:{getattr(actor, 'pk', 0)}"
    require_people_admin(actor)
    return "all"


def _require_offer_sync_access(actor) -> str:
    from modules.hr.services import require_onboarding_offer_sync_access

    require_onboarding_offer_sync_access(actor)
    return "all"


def _job_scope_key(job: HrBackgroundSyncJob) -> str:
    summary = job.summary if isinstance(job.summary, dict) else {}
    raw = summary.get(_SCOPE_KEY_FIELD)
    return str(raw) if isinstance(raw, str) and raw else "all"


def _is_stale(job: HrBackgroundSyncJob, now) -> str | None:
    if job.state == HrBackgroundSyncJob.State.PENDING:
        if job.created_at <= now - PENDING_STALE_TIMEOUT:
            return "后台同步任务排队超时（Worker 未响应），请重试"
    elif job.state == HrBackgroundSyncJob.State.RUNNING:
        anchor = job.started_at or job.updated_at or job.created_at
        if anchor <= now - RUNNING_STALE_TIMEOUT:
            return "后台同步任务执行超时，请重试"
    return None


def _reap_if_stale(job: HrBackgroundSyncJob) -> HrBackgroundSyncJob:
    now = timezone.now()
    reason = _is_stale(job, now)
    if not reason:
        return job
    updated = HrBackgroundSyncJob.objects.filter(pk=job.pk, state=job.state).update(
        state=HrBackgroundSyncJob.State.FAILED,
        error_message=reason,
        completed_at=now,
        updated_at=now,
    )
    if updated:
        job.refresh_from_db()
    return job


def _reap_stale_jobs(kind: str) -> None:
    now = timezone.now()
    HrBackgroundSyncJob.objects.filter(
        kind=kind,
        state=HrBackgroundSyncJob.State.PENDING,
        created_at__lte=now - PENDING_STALE_TIMEOUT,
    ).update(
        state=HrBackgroundSyncJob.State.FAILED,
        error_message="后台同步任务排队超时（Worker 未响应），请重试",
        completed_at=now,
        updated_at=now,
    )
    running = list(
        HrBackgroundSyncJob.objects.filter(
            kind=kind,
            state=HrBackgroundSyncJob.State.RUNNING,
        )
    )
    stale_running_ids = [job.pk for job in running if _is_stale(job, now)]
    if stale_running_ids:
        HrBackgroundSyncJob.objects.filter(
            pk__in=stale_running_ids,
            state=HrBackgroundSyncJob.State.RUNNING,
        ).update(
            state=HrBackgroundSyncJob.State.FAILED,
            error_message="后台同步任务执行超时，请重试",
            completed_at=now,
            updated_at=now,
        )


def _create_or_reuse_job(kind: str, actor, *, scope_key: str) -> tuple[HrBackgroundSyncJob, bool]:
    cutoff = timezone.now() - ACTIVE_DEDUP_WINDOW
    with transaction.atomic():
        _reap_stale_jobs(kind)
        active = list(
            HrBackgroundSyncJob.objects.select_for_update()
            .filter(
                kind=kind,
                state__in=[HrBackgroundSyncJob.State.PENDING, HrBackgroundSyncJob.State.RUNNING],
                created_at__gte=cutoff,
            )
            .order_by("-pk")
        )
        for existing in active:
            if _job_scope_key(existing) != scope_key:
                continue
            if scope_key != "all" and existing.requested_by_id != getattr(actor, "pk", None):
                continue
            return existing, False
        job = HrBackgroundSyncJob.objects.create(
            kind=kind,
            state=HrBackgroundSyncJob.State.PENDING,
            requested_by_id=getattr(actor, "pk", None),
            summary={_SCOPE_KEY_FIELD: scope_key},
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

    scope_key = _personnel_sync_scope_key(actor)
    config = settings.FEISHU_PERSONNEL_SOURCE
    if not config or not config.get("fields"):
        raise HttpError(409, "尚未配置飞书人员主库来源映射")
    job, created = _create_or_reuse_job(
        HrBackgroundSyncJob.Kind.PERSONNEL_SOURCE, actor, scope_key=scope_key
    )
    if created:
        record_business_operation(
            actor=actor,
            action="personnel_source.sync_queued",
            object_type="hr_background_sync_job",
            object_id=job.pk,
            after={"kind": job.kind, "job_id": job.pk, "scope_key": scope_key},
        )
    return _format_personnel_status(job)


def get_personnel_source_sync_status(actor, job_id: int) -> dict:
    scope_key = _personnel_sync_scope_key(actor)
    job = HrBackgroundSyncJob.objects.filter(
        pk=job_id, kind=HrBackgroundSyncJob.Kind.PERSONNEL_SOURCE
    ).first()
    if job is None:
        raise Http404
    job_scope = _job_scope_key(job)
    if scope_key != "all" and (
        job_scope != scope_key or job.requested_by_id != getattr(actor, "pk", None)
    ):
        raise Http404
    job = _reap_if_stale(job)
    return _format_personnel_status(job)


def request_onboarding_offer_sync(actor) -> dict:
    from modules.audit.services import record_business_operation

    scope_key = _require_offer_sync_access(actor)
    if not settings.FEISHU_ONBOARDING_OFFER_SOURCE:
        raise HttpError(409, "当前环境未配置飞书 Offer 源表")
    job, created = _create_or_reuse_job(
        HrBackgroundSyncJob.Kind.ONBOARDING_OFFER, actor, scope_key=scope_key
    )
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
    job = _reap_if_stale(job)
    return _format_offer_status(job)


def run_hr_background_sync(job_id: int) -> dict | None:
    from modules.iam.models import User

    from .onboarding_offer_sync import sync_onboarding_offer_sources
    from .personnel_source import _problem_summary, sync_all_personnel_sources

    with transaction.atomic():
        job = HrBackgroundSyncJob.objects.select_for_update().filter(pk=job_id).first()
        if job is None or job.state != HrBackgroundSyncJob.State.PENDING:
            return None
        scope_key = _job_scope_key(job)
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
            error_msg = ""
            if not succeeded:
                reason = f"（{result['reason']}）" if result.get("reason") else ""
                prefix = f"人员资料同步状态：{result.get('state', 'failed')}{reason}"
                problems = result.get("field_problems") or []
                error_msg = (prefix + _problem_summary(problems, prefix))[:256]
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

    stored_summary = {**serialized, _SCOPE_KEY_FIELD: scope_key}
    HrBackgroundSyncJob.objects.filter(pk=job_id).update(
        state=HrBackgroundSyncJob.State.SUCCEEDED
        if succeeded
        else HrBackgroundSyncJob.State.FAILED,
        summary=stored_summary,
        error_message=error_msg,
        completed_at=timezone.now(),
        updated_at=timezone.now(),
    )
    return serialized
