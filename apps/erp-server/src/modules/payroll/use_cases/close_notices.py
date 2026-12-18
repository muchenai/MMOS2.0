"""关账待办共用持久通知、提交后投递和本人原事件补发。"""

import logging
from datetime import date, timedelta
from functools import partial

from django.db import OperationalError, transaction
from django.db.models import F, Q
from django.utils import timezone
from ninja.errors import HttpError

from modules.iam.models import User
from modules.iam.services import authorization_read_scope
from modules.integration.services import send_hr_user_notice

from ..models import MonthlyPayrollDraft, PayrollAttendanceCycle, PayrollClosingNotice
from .close_notice_preflight import inspect_month
from .monthly_adjustments import draft_month
from .payroll_access import (
    PERM_MONTHLY_SALARY_TRIAL,
    has_payroll_permission,
    require_payroll_permission,
)
from .salary_closing import LOCK, PREPARE, REOPEN, _key, _prior, _receipt, _record

Kind = PayrollClosingNotice.Kind
MAX_ATTEMPTS = 3
STALE_AFTER = timedelta(minutes=15)
RETRYABLE = ("PENDING", "FAILED")
logger = logging.getLogger(__name__)


@authorization_read_scope
def _eligible(user, *, correction=False):
    permissions = (
        (PREPARE, LOCK, REOPEN, "payroll.manage_payslips") if correction else (PREPARE, LOCK)
    )
    return any(has_payroll_permission(user, code) for code in permissions)


def _recipients(*, correction=False):
    users = User.objects.filter(is_active=True, is_integration_principal=False).order_by("pk")
    return [
        pk
        for pk in users.values_list("pk", flat=True).iterator()
        if _eligible(pk, correction=correction)
    ]


def _enqueue(pk):
    from ..tasks import deliver_close_notice

    try:
        deliver_close_notice.delay(pk)
    except Exception:
        PayrollClosingNotice.objects.filter(
            pk=pk, state__in=RETRYABLE, attempts__lt=MAX_ATTEMPTS, resolved_at__isnull=True
        ).update(
            state="FAILED",
            error_code="queue_unavailable",
            attempts=F("attempts") + 1,
            updated_at=timezone.now(),
        )


def _after_commit(pk):
    transaction.on_commit(partial(_enqueue, pk), robust=True)


def create_close_notices(receipt):
    for pk in _recipients(correction=True):
        notice, created = PayrollClosingNotice.objects.get_or_create(
            action=receipt, user_id=pk, kind=Kind.CORRECTION
        )
        if created:
            _after_commit(notice.pk)


def _scan_month(month):
    evidence = inspect_month(month)
    if evidence is None:
        return 0
    recipients = _recipients() if evidence.reasons else []
    with transaction.atomic():
        # 与手工调整、税单确认、锁账使用相同的月锁顺序；长时间的整月读取已在锁外完成。
        cycle = (
            PayrollAttendanceCycle.objects.select_for_update()
            .filter(
                pk=evidence.cycle_id,
                status="SEALED",
                sealed_at__isnull=False,
                version=evidence.cycle_version,
            )
            .first()
        )
        if cycle is None:
            return 0
        draft = (
            MonthlyPayrollDraft.objects.select_for_update(no_key=True).filter(cycle=cycle).first()
        )
        if draft is None:
            if not recipients:
                return 0
            draft = MonthlyPayrollDraft.objects.create(cycle=cycle)
        if draft.state == "LOCKED" or draft.revision != evidence.revision:
            return 0
        notices = PayrollClosingNotice.objects.filter(draft=draft)
        notices.filter(resolved_at__isnull=True).exclude(
            revision=draft.revision, kind__in=evidence.reasons
        ).update(resolved_at=timezone.now())
        created = 0
        for pk in recipients:
            for kind in sorted(evidence.reasons):
                notice, new = notices.get_or_create(
                    draft=draft, revision=draft.revision, user_id=pk, kind=kind
                )
                if new:
                    created += 1
                    _after_commit(notice.pk)
                elif notice.resolved_at is not None:
                    notice.resolved_at = None
                    notice.save(update_fields=("resolved_at", "updated_at"))
                    if notice.state in RETRYABLE and notice.attempts < MAX_ATTEMPTS:
                        _after_commit(notice.pk)
        return created


def scan_close_preflight():
    months = (
        PayrollAttendanceCycle.objects.filter(
            month__gte=date(2026, 12, 1), status="SEALED", sealed_at__isnull=False
        )
        .exclude(monthlypayrolldraft__state="LOCKED")
        .order_by("month")
        .values_list("month", flat=True)
    )
    created = failures = 0
    for month in months:
        try:
            created += _scan_month(month)
        except OperationalError:
            raise
        except Exception:
            # 单月资料异常不能饿死其余开放月份；任务结果与日志只记录月份/计数。
            logger.error("工资前置预检失败，归属月 %s", month.strftime("%Y-%m"))
            failures += 1
    if failures:
        raise RuntimeError(f"工资前置预检有 {failures} 个月未完成")
    return created


def _current():
    return Q(action__isnull=False) | Q(
        draft__state__in=("COLLECTING", "CALCULATED"),
        draft__revision=F("revision"),
        draft__cycle__status="SEALED",
        draft__cycle__sealed_at__isnull=False,
        resolved_at__isnull=True,
    )


def _in_month(month):
    return Q(action__draft__cycle__month=month) | Q(draft__cycle__month=month)


def _message(notice):
    if notice.kind == Kind.CORRECTION:
        period = notice.action.draft.cycle.month.strftime("%Y-%m")
        return (
            f"{period} 工资已发起更正。请在「月薪核对归档」核对依据，重新核对通过后送达更正工资条。"
        )
    period = notice.draft.cycle.month.strftime("%Y-%m")
    return (
        f"{period} 算薪前提醒（草稿版本 {notice.revision}）："
        f"{notice.get_kind_display()}。请前往「月薪核对归档」查看。"
    )


def deliver_close_notice(pk):
    qs = PayrollClosingNotice.objects.filter(
        _current(), pk=pk, state__in=RETRYABLE, attempts__lt=MAX_ATTEMPTS
    )
    candidate = qs.values("draft__cycle__month", "revision", "kind", "user_id").first()
    if candidate is None:
        return False
    correction = candidate["kind"] == Kind.CORRECTION
    authorized = _eligible(candidate["user_id"], correction=correction)
    active, evidence_failed = True, False
    if authorized and not correction:
        # 证件修复或发布件替换可能不增加草稿修订。延迟投递/人工补发同样复核当前原因。
        try:
            evidence = inspect_month(candidate["draft__cycle__month"], reason=candidate["kind"])
        except OperationalError:
            raise  # 数据库不可用，交给有界 Celery 重试，不能将读取失败当作已解决。
        except Exception:
            evidence_failed = True
        else:
            active = (
                evidence is not None
                and evidence.revision == candidate["revision"]
                and candidate["kind"] in evidence.reasons
            )
    with transaction.atomic():
        notice = (
            qs.select_for_update(of=("self",))
            .select_related("action__draft__cycle", "draft__cycle")
            .first()
        )
        if notice is None:
            return False
        if not authorized or not _eligible(notice.user_id, correction=correction):
            notice.state, notice.error_code = "REVOKED", "access_revoked"
        elif evidence_failed:
            notice.state, notice.error_code = "FAILED", "preflight_unavailable"
            notice.attempts += 1
        elif not active:
            notice.resolved_at = timezone.now()
        else:
            notice.state, notice.error_code = "SENDING", ""
            notice.attempts += 1
        notice.save(update_fields=("state", "error_code", "attempts", "resolved_at", "updated_at"))
        if notice.state != "SENDING":
            return evidence_failed and notice.state == "FAILED" and notice.attempts < MAX_ATTEMPTS
    # 网络调用不占据数据库锁；工作进程退出时保留 SENDING，巡检转为待人工核实。
    key = f"payroll-reopen:{pk}" if notice.kind == Kind.CORRECTION else f"payroll-preflight:{pk}"
    try:
        sent = send_hr_user_notice(notice.user_id, _message(notice), message_key=key)
        state, code = ("SENT", "") if sent else ("FAILED", "recipient_unbound")
    except Exception:
        state, code = "UNKNOWN", "delivery_unconfirmed"
    finished = PayrollClosingNotice.objects.filter(
        pk=pk, state="SENDING", attempts=notice.attempts
    ).update(state=state, error_code=code, updated_at=timezone.now())
    return bool(finished and state == "FAILED" and notice.attempts < MAX_ATTEMPTS)


def close_notice_status(actor, month):
    kinds = []
    if _eligible(actor):
        kinds.extend(k for k in Kind.values if k != Kind.CORRECTION)
    if _eligible(actor, correction=True):
        kinds.append(Kind.CORRECTION)
    return list(
        PayrollClosingNotice.objects.filter(
            _in_month(month), _current(), user=actor, kind__in=kinds
        )
        .order_by("-pk")
        .values("id", "kind", "state", "attempts", "error_code")[:50]
    )


@transaction.atomic
def retry_close_notice(actor, *, month, notice_id, idempotency_key):
    user = require_payroll_permission(actor, PERM_MONTHLY_SALARY_TRIAL)
    start, key = draft_month(month), _key(idempotency_key)
    notice = (
        PayrollClosingNotice.objects.select_for_update(of=("self",))
        .select_related("action__draft", "draft")
        .filter(_in_month(start), pk=notice_id, user=user)
        .first()
    )
    if not notice or not _eligible(user, correction=notice.kind == Kind.CORRECTION):
        raise HttpError(404, "当前无此通知")
    old, digest = _prior(user, key, "RETRY_NOTICE", start, [notice_id])
    if old:
        return _receipt(old)
    if notice.state not in ("FAILED", "UNKNOWN", "REVOKED"):
        raise HttpError(409, "仅可补发已失败或已核实未送达的原通知")
    if not PayrollClosingNotice.objects.filter(_current(), pk=notice.pk).exists():
        raise HttpError(409, "原预检版本或阻断原因已失效")
    notice.state, notice.attempts, notice.error_code = "PENDING", 0, ""
    notice.save(update_fields=("state", "attempts", "error_code", "updated_at"))
    _after_commit(notice.pk)
    return _record(
        user, key, "RETRY_NOTICE", notice.draft or notice.action.draft, digest, notice.pk
    )


@transaction.atomic
def recover_close_notices():
    now = timezone.now()
    stale = PayrollClosingNotice.objects.filter(updated_at__lt=now - STALE_AFTER)
    stale.filter(state="SENDING").update(
        state="UNKNOWN", error_code="delivery_unconfirmed", updated_at=now
    )
    ids = list(
        stale.select_for_update(of=("self",), skip_locked=True)
        .filter(_current(), state__in=RETRYABLE, attempts__lt=MAX_ATTEMPTS)
        .order_by("updated_at", "pk")
        .values_list("pk", flat=True)[:100]
    )
    PayrollClosingNotice.objects.filter(pk__in=ids).update(updated_at=now)
    for pk in ids:
        _after_commit(pk)
    return len(ids)
