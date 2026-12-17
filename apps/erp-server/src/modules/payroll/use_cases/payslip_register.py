"""工资条资格、版本、核对与送达。只依赖锁账快照，不回查实时人事或银行卡。"""

from collections import Counter
from decimal import Decimal

from django.db import transaction
from django.db.models import Q
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from erp_server.cli_helpers import facts_digest

from ..models import MonthlyPayrollDraft, PayrollCloseVersion
from ..models.payslips import (
    PayslipCommandReceipt,
    PayslipDeliveryLog,
    PayslipDispute,
    PayslipEligibility,
    PayslipVersion,
)
from .monthly_adjustments import draft_month
from .payroll_access import require_any_payroll_permission, require_payroll_permission
from .payroll_audit import record_payroll_sensitive_audit
from .payslip_projection import fingerprints, project

VIEW = "payroll.view_payslips"
MANAGE = "payroll.manage_payslips"
EXPORT = "payroll.export_payslips"
SETTLE = "payroll.export_salary_settlement"
SUMMARY = "payroll.view_payslip_summary"
State = PayslipEligibility.State


def snapshot(month, **kwargs):
    from .. import services

    return services.locked_salary_snapshot(month, **kwargs)


def lock_current(close_id):
    # 只锁该版本，不反向再锁 cycle/draft；反锁必须取得同一行。调用方保持 atomic。
    close = PayrollCloseVersion.objects.select_for_update().filter(pk=close_id).first()
    if not close:
        raise HttpError(404, "未找到对应的工资版本")
    snap = snapshot(str(close.month)[:7])
    if not snap or snap["id"] != close_id:
        raise HttpError(409, "该工资版本已失效，请刷新")
    return snap


def audit(actor, action, object_type, object_id, *, detail=None, sha=""):
    return record_payroll_sensitive_audit(
        actor=actor,
        action=action,
        object_type=object_type,
        object_id=object_id,
        detail=detail,
        export_sha256=sha,
    )


def receipt(actor, close_id, key, action, params, perform):
    # 所有调用方先取得 close 锁，串行检查幂等键。普通 CLI 回执只引用此领域主键。
    digest = facts_digest(params)
    r = PayslipCommandReceipt.objects.filter(actor=actor, close_id=close_id, key=key).first()
    if r:
        if r.action != action or r.digest != digest:
            raise HttpError(409, "幂等键已用于其他请求")
        return {"receipt_id": r.pk, **r.result}
    result = perform()
    r = PayslipCommandReceipt.objects.create(
        actor=actor, close_id=close_id, action=action, key=key, digest=digest, result=result
    )
    return {"receipt_id": r.pk, **result}


def _open_dispute_people(month, max_close_version, person_ids=None):
    qs = PayslipDispute.objects.filter(
        eligibility__month=month,
        eligibility__close_version__lte=max_close_version,
    )
    if person_ids is not None:
        qs = qs.filter(eligibility__person_id__in=person_ids)
    latest = {}
    for pid, action in qs.order_by("created_at", "pk").values_list(
        "eligibility__person_id", "action"
    ):
        latest[pid] = action
    return {pid for pid, action in latest.items() if action == "OPEN"}


@transaction.atomic
@sensitive_variables()
def open_generation(close_id):
    """锁账四联动之一：只写资格和差异，不生成文件、不投递任务。"""
    snap = lock_current(close_id)
    month, version = snap["month"], snap["version"]
    if PayslipEligibility.objects.filter(close_id=close_id).exists():
        return
    open_disputes = _open_dispute_people(month, version) if version > 1 else set()
    history = PayslipEligibility.objects.filter(month=month, close_version__lt=version)
    issued = {
        e.person_id: e
        for e in history.filter(slip__isnull=False)
        .select_related("slip")
        .order_by("person_id", "-close_version")
        .distinct("person_id")
    }
    # 从未出具过才与首次资格比较；中途多次重锁不能取消待出的更正。
    first_eligible = (
        dict(
            history.filter(close_version=1, slip__isnull=True).values_list(
                "person_id", "fingerprint"
            )
        )
        if version > 1
        else {}
    )
    entries = []
    for row in snap["rows"]:
        pid = row["person_id"]
        groups, as_difference = project(row)
        by_group, fingerprint = fingerprints(groups, as_difference)
        prev = issued.get(pid)
        same = bool(prev and prev.fingerprint == fingerprint)
        changed = []
        if not same and version > 1:
            if prev:
                prior, _ = fingerprints(prev.slip.employee_groups, prev.slip.as_difference)
                changed = [
                    k for k in dict.fromkeys([*by_group, *prior]) if by_group.get(k) != prior.get(k)
                ]
            elif first_eligible.get(pid) != fingerprint:
                changed = ["本月核准明细"]
        entries.append(
            PayslipEligibility(
                close_id=close_id,
                month=month,
                close_version=version,
                person_id=pid,
                employee_no=row["employee_no"],
                name=row["name"],
                department=row.get("department") or "",
                employment_status=row.get("employment_status") or "",
                fingerprint=fingerprint,
                changed_groups=changed,
                slip_id=prev.slip_id if same else None,
                state=(
                    (State.DISPUTED if pid in open_disputes else prev.state)
                    if same
                    else State.PENDING
                ),
            )
        )
    PayslipEligibility.objects.bulk_create(entries)


def resolve_close_id(actor, *, close_id=None, month=None, reason="", materialize=False):
    if close_id is not None:
        return close_id
    if not month:
        raise HttpError(422, "请提供工资版本编号或月份")
    snap = snapshot(month)
    if snap:
        return snap["id"]
    if materialize:
        from .. import services

        return services.materialize_calculated_close(actor, month=month, reason=reason)
    raise HttpError(409, "本月暂无有效的工资条记录")


def period(actor, month):
    from .. import services

    require_any_payroll_permission(actor, VIEW, MANAGE, EXPORT, SETTLE, SUMMARY)
    start = draft_month(month)
    draft = MonthlyPayrollDraft.objects.filter(cycle__month=start).first()
    snap = snapshot(month)
    if snap:
        return {
            "month": month,
            "close_id": snap["id"],
            "version": snap["version"],
            "ready": True,
            "state": "LOCKED" if (draft and draft.state == "LOCKED") else "CALCULATED",
            "calculation_id": None,
        }
    calc = services.calculated_salary_snapshot(month)
    if calc:
        return {
            "month": month,
            "close_id": None,
            "version": calc["version"],
            "ready": True,
            "state": "CALCULATED",
            "calculation_id": calc["id"],
        }
    return {
        "month": month,
        "close_id": None,
        "version": None,
        "ready": False,
        "state": draft.state if draft else "COLLECTING",
        "calculation_id": None,
    }


@transaction.atomic
@sensitive_variables()
def generate(actor, *, close_id=None, month=None, reason="", idempotency_key, all_staff=False):
    user = require_payroll_permission(actor, MANAGE)
    close_id = resolve_close_id(
        user, close_id=close_id, month=month, reason=reason, materialize=True
    )
    snap = lock_current(close_id)

    def perform():
        rows = {r["person_id"]: r for r in snap["rows"]}
        entries = list(PayslipEligibility.objects.filter(close_id=close_id).select_related("slip"))
        if {e.person_id for e in entries} != rows.keys():
            raise HttpError(409, "工资条资格未完整开放")
        pending = []
        versions = []
        for e in entries:
            if e.slip_id and (not all_staff or e.slip.close_id == close_id):
                continue
            if e.close_version > 1 and not all_staff and not e.changed_groups:
                # 即便此前尚未出具过，无变动人员也不自动收到更正版。可显式按全员出具。
                continue
            groups, as_difference = project(rows[e.person_id])
            if fingerprints(groups, as_difference)[1] != e.fingerprint:
                raise HttpError(409, "工资明细与可生成工资条的人员不一致")
            corrected = snap["version"] > 1
            if corrected and not snap["reason"].strip():
                raise HttpError(409, "更正版缺少核准原因")
            # 锁账内部原因可含其他人的薪资或证件；员工只看到本人的具体变动分组。
            employee_reason = (
                (
                    "已重新核准：" + "、".join(e.changed_groups)
                    if e.changed_groups
                    else "本次重新核准后统一出具，个人明细未变。"
                )
                if corrected
                else ""
            )
            versions.append(
                PayslipVersion(
                    close_id=close_id,
                    person_id=e.person_id,
                    month=e.month,
                    version=e.close_version,
                    employee_groups=groups,
                    as_difference=as_difference,
                    correction_reason=snap["reason"] if corrected else "",
                    employee_reason=employee_reason,
                    generated_by=user,
                )
            )
            pending.append(e)
        # PostgreSQL 批量 INSERT RETURNING，避免锁住整个工资月时逐人往返两次。
        PayslipVersion.objects.bulk_create(versions, batch_size=250)
        open_disputes = (
            _open_dispute_people(snap["month"], snap["version"], [e.person_id for e in pending])
            if pending
            else set()
        )
        for entry, slip in zip(pending, versions, strict=True):
            entry.slip_id = slip.pk
            entry.state = (
                State.DISPUTED
                if entry.state == State.DISPUTED or entry.person_id in open_disputes
                else State.GENERATED
            )
        PayslipEligibility.objects.bulk_update(pending, ["slip", "state"], batch_size=250)
        count = len(pending)
        audit(
            user,
            "payslip.generate",
            "PayrollCloseVersion",
            close_id,
            detail={"generated": count, "all_staff": all_staff},
        )
        return {"count": count}

    return receipt(user, close_id, idempotency_key, "generate", {"all_staff": all_staff}, perform)


def ledger(
    actor,
    *,
    month,
    version=None,
    department="",
    search="",
    employment_status="",
    offset=0,
    limit=30,
):
    if version is not None:
        require_payroll_permission(actor, MANAGE)
    else:
        require_any_payroll_permission(actor, VIEW, MANAGE)
    snap = snapshot(month) if version is None else None
    qs = PayslipEligibility.objects.filter(month=month).select_related("slip")
    if version is not None:
        qs = qs.filter(close_version=version)
    elif snap:
        qs = qs.filter(close_id=snap["id"])
    else:
        qs = qs.none()
    if department:
        qs = qs.filter(department=department)
    if search.strip():
        qs = qs.filter(Q(name__icontains=search.strip()) | Q(employee_no__icontains=search.strip()))
    if employment_status:
        qs = qs.filter(employment_status=employment_status)
    return {
        "count": qs.count(),
        "items": [
            {
                "id": e.pk,
                "person_id": e.person_id,
                "employee_no": e.employee_no,
                "name": e.name,
                "department": e.department,
                "employment_status": e.employment_status,
                "close_version": e.close_version,
                "slip_id": e.slip_id,
                "version": e.slip.version if e.slip else None,
                "state": e.state,
            }
            for e in qs.order_by("employee_no", "person_id")[offset : offset + limit]
        ],
    }


def _entry(entry_id):
    e = PayslipEligibility.objects.select_related("slip").filter(pk=entry_id).first()
    if not e:
        raise HttpError(404, "找不到工资条记录")
    if not e.slip_id:
        raise HttpError(409, "工资条尚未生成")
    return e


def _view(slip):
    return {
        "month": slip.month,
        "version": slip.version,
        "reason": slip.employee_reason,
        "groups": slip.employee_groups,
    }


@transaction.atomic
def preview(actor, entry_id):
    user = require_any_payroll_permission(actor, VIEW, MANAGE)
    e = _entry(entry_id)
    lock_current(e.close_id)
    e = _entry(entry_id)
    audit(user, "payslip.preview", "PayslipVersion", e.slip_id)
    return _view(e.slip)


def reconcile(actor, entry_id):
    user = require_payroll_permission(actor, MANAGE)
    e = _entry(entry_id)
    # 历史也可核对：可回溯本人同工资月截至当前锁账版本的全部办理与异议，但不混入后续锁账版本的记录。
    q = Q(
        eligibility__month=e.month,
        eligibility__person_id=e.person_id,
        eligibility__close_version__lte=e.close_version,
    )
    events = [
        (
            event.pk,
            {
                "action": event.action,
                "actor_id": event.actor_id,
                "at": event.created_at,
                "note": event.note,
            },
        )
        for model in (PayslipDeliveryLog, PayslipDispute)
        for event in model.objects.filter(q)
    ]
    audit(user, "payslip.reconcile", "PayslipVersion", e.slip_id)
    return {
        **_view(e.slip),
        "as_difference": e.slip.as_difference,
        "internal_reason": e.slip.correction_reason,
        "state": e.state,
        "events": [item for _, item in sorted(events, key=lambda pair: (pair[1]["at"], pair[0]))],
    }


def summary(actor, month):
    from .. import services

    require_payroll_permission(actor, SUMMARY)
    snap = snapshot(month)
    if not snap:
        calc = services.calculated_salary_snapshot(month)
        if not calc:
            raise HttpError(409, "当月尚未完成试算核对")
        totals = {
            k: format(sum((Decimal(r["columns"][k]) for r in calc["rows"]), Decimal(0)), ".2f")
            for k in ("AU", "BA", "BB")
        }
        return {
            "month": month,
            "version": calc["version"],
            "people": len(calc["rows"]),
            "states": {"PENDING": len(calc["rows"])} if calc["rows"] else {},
            **totals,
        }
    entries = PayslipEligibility.objects.filter(close_id=snap["id"])
    states = Counter(entries.values_list("state", flat=True))
    # 固定整月唯一范围；不开放按姓名/工号/部门筛选或任意下钻。
    totals = {
        k: format(sum((Decimal(r["columns"][k]) for r in snap["rows"]), Decimal(0)), ".2f")
        for k in ("AU", "BA", "BB")
    }
    return {
        "month": month,
        "version": snap["version"],
        "people": len(snap["rows"]),
        "states": dict(states),
        **totals,
    }


@transaction.atomic
def register(actor, entry_id, *, expected_slip_id, action, note, idempotency_key):
    user = require_payroll_permission(actor, MANAGE)
    e = _entry(entry_id)
    lock_current(e.close_id)
    e = _entry(entry_id)
    if e.slip_id != expected_slip_id:
        raise HttpError(409, "出具版本已变，请刷新核对")
    note = note.strip()
    if (
        action not in {"DELIVERED", "OPEN", "RESOLVE"}
        or len(note) > 500
        or (action != "DELIVERED" and not note)
    ):
        raise HttpError(422, "登记类型或备注不合法")

    def perform():
        allowed, next_state = {
            "DELIVERED": (State.EXPORTED, State.DELIVERED),
            "OPEN": (State.DELIVERED, State.DISPUTED),
            "RESOLVE": (State.DISPUTED, State.DELIVERED),
        }[action]
        if e.state != allowed:
            raise HttpError(409, "当前送达或异议状态不允许该操作")
        if action == "RESOLVE":
            this_slip_logs = set(
                PayslipDeliveryLog.objects.filter(
                    slip_id=e.slip_id,
                    eligibility__close_version__lte=e.close_version,
                ).values_list("action", flat=True)
            )
            prior_delivered = (
                not e.changed_groups
                and PayslipDeliveryLog.objects.filter(
                    eligibility__month=e.month,
                    eligibility__person_id=e.person_id,
                    eligibility__close_version__lte=e.close_version,
                    action="DELIVERED",
                ).exists()
            )
            if "DELIVERED" in this_slip_logs or prior_delivered:
                next_state = State.DELIVERED
            elif "EXPORTED" in this_slip_logs:
                next_state = State.EXPORTED
            else:
                next_state = State.GENERATED
        model = PayslipDeliveryLog if action == "DELIVERED" else PayslipDispute
        event = model.objects.create(
            eligibility=e, slip_id=e.slip_id, actor=user, action=action, note=note
        )
        e.state = next_state
        e.save(update_fields=["state"])
        audit(
            user,
            "payslip." + action.lower(),
            model.__name__,
            event.pk,
            detail={
                "entry_id": e.pk,
                "slip_id": e.slip_id,
                "before": str(allowed),
                "after": str(next_state),
            },
        )
        return {"count": 1}

    return receipt(
        user,
        e.close_id,
        idempotency_key,
        "register",
        {"entry": entry_id, "slip": expected_slip_id, "action": action, "note": note},
        perform,
    )
