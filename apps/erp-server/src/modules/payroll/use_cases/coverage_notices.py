"""每日同一人同一类预警只创建一个事件，通知不携带任何员工姓名或费用。"""

from collections import Counter
from functools import partial
from uuid import NAMESPACE_URL, uuid5

from django.contrib.auth import get_user_model
from django.db import transaction
from ninja.errors import HttpError

from modules.integration import services as integration

from ..models.benefit_coverage import CoverageNotice, CoverageTask
from .coverage_common import VIEW, current_day, lock_domain, outcome, period, policy
from .coverage_read import fund_alerts, liability_alerts
from .coverage_tasks import generate
from .payroll_access import has_payroll_permission


def delivery_config(cfg):
    d = cfg.get("notifications") or {}
    if not isinstance(d, dict):
        raise HttpError(409, "预警通知配置无效")
    recipients = d.get("recipient_ids")
    limit, seconds = d.get("max_attempts"), d.get("retry_seconds")
    if (
        not isinstance(recipients, list)
        or not recipients
        or len(recipients) > 200
        or not all(type(i) is int and i > 0 for i in recipients)
        or type(limit) is not int
        or not 1 <= limit <= 8
        or type(seconds) is not int
        or not 1 <= seconds <= 86400
    ):
        raise HttpError(409, "通知收件人名单、有限重试次数或间隔未确认")
    return set(recipients), limit, seconds


def _dispatch(notice_id, countdown):
    from ..coverage_tasks import notify

    try:
        notify.apply_async(args=[notice_id], countdown=countdown)
    except Exception:
        CoverageNotice.objects.filter(pk=notice_id, status="PENDING").update(
            status="FAILED", error="BROKER_UNAVAILABLE"
        )


def enqueue(notice_id, *, countdown=0):
    transaction.on_commit(partial(_dispatch, notice_id, countdown), robust=True)


def scan(kind, day=None):
    day = day or current_day()
    month = period(day)
    cfg = policy(kind, month)
    with transaction.atomic():
        lock_domain()
        changed = generate(None, kind, day=day, preview_digest=None)
        alerts = fund_alerts(month, cfg)[0] if kind == "FUND" else liability_alerts(month, day, cfg)
        counts = Counter(a["code"] for a in alerts)
        if kind == "FUND":
            slot = "EARLY_MONTH" if day.day == 1 else "MID_MONTH" if day.day == 15 else None
            if slot:
                for action in CoverageTask.objects.filter(
                    profile__kind=kind,
                    batch_month=month,
                    round=slot,
                    status__in=("PENDING", "FAILED"),
                ).values_list("action", flat=True):
                    counts["FUND_TODO_" + action] += 1
        if not counts:
            return changed
        # 缺通知配置只阻断递送，保留核心待办及可在页面查询的预警。
        try:
            recipients, _, _ = delivery_config(cfg)
        except HttpError:
            return {**changed, "notification_state": "CONFIG_MISSING"}
        for user in get_user_model().objects.filter(pk__in=recipients, is_active=True):
            if not has_payroll_permission(user, VIEW[kind]):
                continue
            for code, count in counts.items():
                n, _ = CoverageNotice.objects.get_or_create(
                    kind=kind, recipient=user, day=day, code=code, defaults={"count": count}
                )
                if n.status == "PENDING":
                    enqueue(n.pk)
    return changed


def deliver_notice(notice_id):
    with transaction.atomic():
        n = CoverageNotice.objects.select_for_update().select_related("recipient").get(pk=notice_id)
        if n.status != "PENDING":
            return n.status
        try:
            ids, limit, seconds = delivery_config(policy(n.kind, n.day))
        except HttpError:
            n.status, n.error = "FAILED", "CONFIG_UNAVAILABLE"
        else:
            if n.recipient_id not in ids or not has_payroll_permission(n.recipient, VIEW[n.kind]):
                n.status, n.error = "FAILED", "RECIPIENT_REVOKED"
            elif n.attempts >= limit:
                n.status, n.error = "FAILED", "RETRY_EXHAUSTED"
            else:
                n.status, n.error, n.attempts = "SENDING", "", n.attempts + 1
        n.save(update_fields=("status", "error", "attempts", "updated_at"))
        if n.status != "SENDING":
            return n.status
    # 不持有数据库锁跨网络；稳定的 UUID 不泄露业务参数。
    key = str(uuid5(NAMESPACE_URL, f"payroll.coverage.notice:{n.pk}:{n.day}"))
    try:
        delivered = integration.send_hr_user_notice(
            n.recipient_id,
            f"保障待办：{n.day} 有 {n.count} 项 {n.code}，请登录薪酬保障台核对。",
            message_key=key,
        )
        status, error = ("SENT", "") if delivered else ("FAILED", "RECIPIENT_UNBOUND")
    except Exception:
        # 网关可能已经送达，不盲重发。授权人核实原事件后可在有限次数内补发。
        status, error = "UNKNOWN", "DELIVERY_UNCERTAIN"
    with transaction.atomic():
        n = CoverageNotice.objects.select_for_update().get(pk=notice_id)
        if n.status == "SENDING":
            n.status, n.error = status, error
            if error == "RECIPIENT_UNBOUND" and n.attempts < limit:
                n.status = "PENDING"
                enqueue(n.pk, countdown=seconds)
            n.save(update_fields=("status", "error", "updated_at"))
        return n.status


def retry_notice(user, kind, *, notice_id, expected_attempts, verified_not_delivered):
    n = CoverageNotice.objects.select_for_update().filter(pk=notice_id, kind=kind).first()
    if not n:
        raise HttpError(404, "通知事件不存在")
    ids, limit, _ = delivery_config(policy(kind, n.day))
    if n.status == "SENDING":
        # 另一递送仍可能在执行；在人工核实前至少跨过请求超时窗口。
        from django.utils import timezone

        if (timezone.now() - n.updated_at).total_seconds() < 600:
            raise HttpError(409, "递送仍在执行")
    if (
        n.status not in ("FAILED", "UNKNOWN", "SENDING", "PENDING")
        or not verified_not_delivered
        or n.attempts != expected_attempts
        or n.attempts >= limit
        or n.recipient_id not in ids
        or not has_payroll_permission(n.recipient, VIEW[kind])
    ):
        raise HttpError(409, "请核实原事件、收件权限及剩余重试次数")
    n.status, n.error = "PENDING", ""
    n.save(update_fields=("status", "error", "updated_at"))
    enqueue(n.pk)
    return outcome(n)
