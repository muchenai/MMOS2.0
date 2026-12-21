"""授权待办与无金额通知。发送动作与备资/审批导出事务隔离。"""

from datetime import timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from ninja.errors import HttpError

from modules.iam.models import User
from modules.iam.services import read_scope
from modules.integration import services as integration

from ..models.funding import FundingEstimate, FundingNotice
from .funding_totals import GENERATE, LOCK, VIEW, previous
from .payroll_access import has_payroll_permission, payroll_permission_recipient_user_ids

MAX_ATTEMPTS = settings.PAYROLL_FUNDING_NOTICE_ATTEMPTS


def eligible(actor, kind):
    if kind == FundingNotice.Kind.APPROVAL:
        allowed = settings.PAYROLL_CLOSE_CONFIG.get("lock_user_ids")
        actor_id = actor if type(actor) is int else getattr(actor, "pk", None)
        return (
            isinstance(allowed, list)
            and all(type(i) is int and i > 0 for i in allowed)
            and actor_id in allowed
            and has_payroll_permission(actor, LOCK)
        )
    return has_payroll_permission(actor, GENERATE) or has_payroll_permission(actor, VIEW)


def _enqueue(notice_id):
    from ..tasks import deliver_funding_notice

    try:
        deliver_funding_notice.delay(notice_id)
    except Exception:
        # 即便 broker 未接通，库内待办依旧可见；巡检重新投递，达到上限保留失败供原事件补发。
        FundingNotice.objects.filter(
            pk=notice_id, state__in=["PENDING", "FAILED"], attempts__lt=MAX_ATTEMPTS
        ).update(
            state="FAILED",
            failure_code="queue_unavailable",
            attempts=F("attempts") + 1,
            updated_at=timezone.now(),
        )


@transaction.atomic
def create_notices(month, kind, digest=""):
    if kind == FundingNotice.Kind.APPROVAL:
        allowed = settings.PAYROLL_CLOSE_CONFIG.get("lock_user_ids")
        if not (isinstance(allowed, list) and all(type(i) is int and i > 0 for i in allowed)):
            return 0
        with read_scope():
            recipient_ids = sorted(
                actor.pk
                for actor in User.objects.filter(
                    pk__in=allowed, is_active=True, is_integration_principal=False
                ).only("pk", "is_superuser", "is_active", "is_integration_principal")
                if eligible(actor, kind)
            )
    else:
        recipient_ids = payroll_permission_recipient_user_ids(GENERATE, VIEW)

    created = 0
    for recipient_id in recipient_ids:
        notice, new = FundingNotice.objects.get_or_create(
            month=month, recipient_id=recipient_id, kind=kind, digest=digest
        )
        if new:
            created += 1
            transaction.on_commit(lambda pk=notice.pk: _enqueue(pk), robust=True)
    return created


def on_eighth(*, today=None):
    today = today or timezone.localdate(timezone=ZoneInfo("Asia/Shanghai"))
    if today.day != 8:
        return 0
    return create_notices(previous(today.replace(day=1)), FundingNotice.Kind.ESTIMATE)


def _message(notice):
    from .. import services

    period = notice.month.strftime("%Y-%m")
    if notice.kind == FundingNotice.Kind.APPROVAL:
        snapshot = services.calculated_salary_snapshot(notice.month)
        if not snapshot or snapshot["digest"] != notice.digest:
            return None
        return f"{period} 核对附件已导出。飞书终审后请核对试算摘要、关联飞书审批单完成归档。"
    latest = (
        FundingEstimate.objects.filter(month=notice.month)
        .only("version", "summary")
        .order_by("-version")
        .first()
    )
    if latest is None:
        return (
            f"{period} 实发薪资备资预估已可生成。请核对当期出勤、补贴、提成及五险一金和个税来源。"
        )
    pending = list(latest.summary["groups"][0]["pending"])
    return f"{period} 备资预估 V{latest.version} 已生成。" + (
        "待核来源：" + "；".join(pending[:5]) if pending else "请在授权页面核对来源与汇总。"
    )


@transaction.atomic
def deliver(notice_id):
    notice = FundingNotice.objects.select_for_update().filter(pk=notice_id).first()
    if not notice or notice.state in {"SENT", "REVOKED"} or notice.attempts >= MAX_ATTEMPTS:
        return False
    text = _message(notice) if eligible(notice.recipient_id, notice.kind) else None
    if text is None:
        notice.state, notice.failure_code = "REVOKED", "authorization_or_version_changed"
    else:
        notice.attempts += 1
        try:
            sent = integration.send_hr_user_notice(
                notice.recipient_id, text, message_key=f"payroll-funding:{notice.pk}"
            )
            notice.state, notice.failure_code = (
                ("SENT", "") if sent else ("FAILED", "hr_identity_unavailable")
            )
        except Exception:
            # 不把第三方异常中的收件人、凭据或消息内容写到任务结果。
            notice.state, notice.failure_code = "FAILED", "delivery_unconfirmed"
    notice.save(update_fields=("state", "attempts", "failure_code", "updated_at"))
    return notice.state == "FAILED" and notice.attempts < MAX_ATTEMPTS


@transaction.atomic
def recover():
    ids = list(
        FundingNotice.objects.select_for_update(skip_locked=True)
        .filter(
            state__in=["PENDING", "FAILED"],
            attempts__lt=MAX_ATTEMPTS,
            updated_at__lt=timezone.now()
            - timedelta(seconds=settings.PAYROLL_FUNDING_RECOVERY_SECONDS),
        )
        .order_by("updated_at")[:100]
        .values_list("pk", flat=True)
    )
    FundingNotice.objects.filter(pk__in=ids).update(updated_at=timezone.now())
    for pk in ids:
        transaction.on_commit(lambda pk=pk: _enqueue(pk), robust=True)
    return len(ids)


def notice_receipt(actor, audit_id):
    from django.shortcuts import get_object_or_404

    from ..models import PayrollSensitiveAuditLog

    log = get_object_or_404(
        PayrollSensitiveAuditLog, pk=audit_id, actor=actor, action="funding.notice_retry"
    )
    notice = get_object_or_404(FundingNotice, pk=log.object_id, recipient=actor)
    if not eligible(actor, notice.kind):
        raise HttpError(404, "当前无此提醒权限")
    return {"id": notice.pk, "audit_id": log.pk}


@transaction.atomic
def retry_own_notice(actor, notice_id):
    from .payroll_audit import record_payroll_sensitive_audit

    notice = (
        FundingNotice.objects.select_for_update()
        .filter(pk=notice_id, recipient_id=getattr(actor, "pk", None))
        .first()
    )
    if not notice or not eligible(actor, notice.kind):
        raise HttpError(404, "未找到可补发的本人提醒")
    if notice.state != "FAILED":
        raise HttpError(409, "仅已失败提醒允许补发")
    notice.state, notice.failure_code, notice.attempts = "PENDING", "", 0
    notice.save(update_fields=("state", "failure_code", "attempts", "updated_at"))
    log = record_payroll_sensitive_audit(
        actor=actor, action="funding.notice_retry", object_type="FundingNotice", object_id=notice.pk
    )
    transaction.on_commit(lambda: _enqueue(notice.pk), robust=True)
    return {"id": notice.pk, "audit_id": log.pk}
