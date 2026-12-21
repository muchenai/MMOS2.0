"""归属月版本和读取边界：每次重算追加新快照，幂等重放绝不重读上游改写历史。"""

from decimal import localcontext
from uuid import UUID

from django.db import connection, transaction
from django.shortcuts import get_object_or_404
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from .. import services
from ..models.funding import FundingEstimate, FundingNotice
from .funding_sources import collect
from .funding_totals import (
    GENERATE,
    VIEW,
    complete_sum,
    dec,
    enabled_extras,
    estimate_groups,
    money,
    previous,
    with_actual,
)
from .monthly_adjustments import draft_month
from .payroll_access import require_payroll_permission
from .payroll_audit import record_payroll_sensitive_audit


def stamp(s):
    return {
        "id": s.pk,
        "month": s.month.strftime("%Y-%m"),
        "version": s.version,
        "created_at": s.created_at,
    }


def lock_month(month):
    # 同月首次生成也须串行化，但不创建/锁定正式工资草稿或考勤周期。
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_advisory_xact_lock(hashtext('payroll.funding_estimate'), %s)",
            [month.year * 12 + month.month],
        )


def list_estimates(actor, *, month):
    user = require_payroll_permission(actor, VIEW)
    month = draft_month(month)
    items = (
        FundingEstimate.objects.filter(month=month)
        .only("pk", "month", "version", "created_at")
        .order_by("-version")
    )
    notices = list(
        FundingNotice.objects.filter(month=month, recipient=user)
        .exclude(state="REVOKED")
        .order_by("-pk")
        .values("id", "kind", "state", "digest", "failure_code")
    )
    # 待办完成或试算更新后不再显示“待锁账”；历史事件保留备查。
    if any(n["kind"] == "APPROVAL" for n in notices):
        from .funding_notices import eligible

        current = services.calculated_salary_snapshot(month) if eligible(user, "APPROVAL") else None
        notices = [
            n
            for n in notices
            if n["kind"] != "APPROVAL" or (current and n["digest"] == current["digest"])
        ]
    return {"items": [stamp(s) for s in items], "notices": notices}


def current_locked(month):
    return services.locked_salary_snapshot(month, current_only=True)


def detail(actor, *, estimate_id):
    require_payroll_permission(actor, VIEW)
    s = get_object_or_404(FundingEstimate.objects.defer("evidence"), pk=estimate_id)
    locked = current_locked(s.month)
    return {
        **stamp(s),
        "previous_version": s.summary["previous_version"],
        "locked_version": locked["version"] if locked else None,
        "groups": with_actual(s.summary, locked),
    }


def receipt(actor, *, estimate_id):
    user = require_payroll_permission(actor, GENERATE)
    return stamp(
        get_object_or_404(
            FundingEstimate.objects.only("pk", "month", "version", "created_at"),
            pk=estimate_id,
            actor=user,
        )
    )


@sensitive_variables()
@transaction.atomic
def generate(actor, *, month, idempotency_key):
    user = require_payroll_permission(actor, GENERATE)
    month = draft_month(month)
    try:
        key = UUID(str(idempotency_key))
    except (TypeError, ValueError):
        raise HttpError(422, "生成预估须提供有效请求编号") from None
    lock_month(month)
    existing = (
        FundingEstimate.objects.filter(month=month, actor=user, request_key=key)
        .only("pk", "month", "version", "created_at")
        .first()
    )
    if existing:
        return stamp(existing)
    version = (
        FundingEstimate.objects.filter(month=month)
        .order_by("-version")
        .values_list("version", flat=True)
        .first()
        or 0
    ) + 1
    extras = enabled_extras()
    with localcontext(prec=48):
        prior = current_locked(previous(month))
        rows, names, unresolved = collect(month, prior, extras)
        groups = estimate_groups(rows, names, prior, extras)
        if unresolved:
            for group in groups:
                group["pending"].update(unresolved)
                for metric in ("gross", "withheld", "net", "change", "change_percent"):
                    group[metric] = None
        if "employer_liability" in extras:
            ids = [g["entity_id"] for g in groups[1:] if g["entity_id"] is not None]
            fees = dict(services.coverage.confirmed_employer_liability_amounts(month, ids))
            missing_ids = [eid for eid in ids if eid not in fees]
            fallback_fn = getattr(services.coverage, "estimated_employer_liability_amounts", None)
            fb_fees, fb_sources = (
                fallback_fn(month, missing_ids) if fallback_fn and missing_ids else ({}, {})
            )
            all_fees = {**fb_fees, **fees}
            for i, group in enumerate(groups):
                fee = (
                    complete_sum(dec(all_fees.get(g["entity_id"])) for g in groups[1:])
                    if i == 0
                    else dec(all_fees.get(group["entity_id"]))
                )
                group["extras"]["employer_liability"] = money(fee)
                if i > 0 and group["entity_id"] in fb_sources:
                    src_label = fb_sources[group["entity_id"]]
                    group["sources"][src_label] = group["sources"].get(src_label, 0) + 1
                    groups[0]["sources"][src_label] = groups[0]["sources"].get(src_label, 0) + 1
                if fee is None:
                    group["pending"]["单位责任险月账待补（主体）"] = (
                        sum(g["entity_id"] not in all_fees for g in groups[1:]) if i == 0 else 1
                    )
        obj = FundingEstimate.objects.create(
            month=month,
            actor=user,
            request_key=key,
            version=version,
            evidence=rows,
            summary={
                "groups": groups,
                "previous_id": prior["id"] if prior else None,
                "previous_version": prior["version"] if prior else None,
            },
        )
    record_payroll_sensitive_audit(
        actor=user,
        action="funding.estimate_generated",
        object_type="FundingEstimate",
        object_id=obj.pk,
        detail={"month": month.isoformat(), "version": version, "people": len(rows)},
    )
    return stamp(obj)
