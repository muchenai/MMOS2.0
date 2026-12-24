"""工资条资格、版本、核对与送达。只依赖锁账快照，不回查实时人事或银行卡。"""

from collections import Counter
from decimal import Decimal

from django.db import DataError, IntegrityError, transaction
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
from .payroll_access import (
    has_payroll_permission,
    require_any_payroll_permission,
    require_payroll_permission,
)
from .payroll_audit import record_payroll_sensitive_audit
from .payslip_projection import fingerprints, project

VIEW = "payroll.view_payslips"
MANAGE = "payroll.manage_payslips"
EXPORT = "payroll.export_payslips"
SETTLE = "payroll.export_salary_bank"
SUMMARY = "payroll.view_payslip_summary"
State = PayslipEligibility.State


def snapshot(month, **kwargs):
    from .. import services

    snap = services.locked_salary_snapshot(month, **kwargs)
    return snap if snap and snap["archived"] else None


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


@transaction.atomic
def open_generation(close_id):
    """归档事务只登记待处理人员。提交后出具，回滚不会生成工资条。"""
    snap = lock_current(close_id)
    existing = PayslipEligibility.objects.filter(close_id=close_id)
    if existing.exists():
        # 升级前试算已冻结、尚未出具的记录，收到真实终审后补齐。已出具或已失败者不再自动处理。
        if existing.filter(slip=None, generation_error="").exists():
            transaction.on_commit(lambda: _issue_archived(close_id), robust=True)
        return
    PayslipEligibility.objects.bulk_create(
        [
            PayslipEligibility(
                close_id=close_id,
                month=snap["month"],
                close_version=snap["version"],
                person_id=row["person_id"],
                employee_no=row["employee_no"],
                name=row["name"],
                department=row.get("department") or "",
                employment_status=row.get("employment_status") or "",
            )
            for row in snap["rows"]
        ],
        batch_size=250,
    )
    transaction.on_commit(lambda: _issue_archived(close_id), robust=True)


def _issue_archived(close_id):
    try:
        with transaction.atomic():
            snap = lock_current(close_id)
            actor = PayrollCloseVersion.objects.get(pk=close_id).locked_by
            _issue(actor, snap, retry=False)
    except Exception:
        # 整批持久化失败后仍保留可操作的失败项。异常可能包含工资或卡号，不写入日志。
        failed = PayslipEligibility.objects.filter(close_id=close_id, slip=None).update(
            generation_error="工资条生成未完成，请重试"
        )
        if failed:
            audit(
                PayrollCloseVersion.objects.get(pk=close_id).locked_by,
                "payslip.generate_failed",
                "PayrollCloseVersion",
                close_id,
                detail={"count": failed},
            )


@sensitive_variables()
def _issue(user, snap, *, retry):
    close_id = snap["id"]
    waiting = PayslipEligibility.objects.filter(close_id=close_id, slip=None)
    waiting = waiting.exclude(generation_error="") if retry else waiting.filter(generation_error="")
    entries = list(waiting.order_by("person_id"))
    if not entries:
        return {"count": 0}
    rows = {row["person_id"]: row for row in snap["rows"]}
    history = (
        PayslipEligibility.objects.filter(
            month=snap["month"], close_version__lt=snap["version"], slip__isnull=False
        )
        .select_related("slip")
        .order_by("person_id", "-close_version")
        .distinct("person_id")
    )
    previous = {entry.person_id: entry for entry in history}
    pending = []
    failed = []
    for entry in entries:
        prior = previous.get(entry.person_id)
        try:
            groups, difference = project(rows[entry.person_id])
            by_group, fingerprint = fingerprints(groups)
            old = fingerprints(prior.slip.employee_groups)[0] if prior else {}
            changed = (
                [
                    title
                    for title in dict.fromkeys([*by_group, *old])
                    if by_group.get(title) != old.get(title)
                ]
                if prior
                else []
            )
        except Exception:
            entry.generation_error = "工资条明细生成失败，请核对归档数据后重试"
            failed.append(entry.person_id)
            continue
        entry.as_difference = difference
        entry.fingerprint = fingerprint
        entry.generation_error = ""
        if prior and not changed:
            entry.slip_id = prior.slip_id
            entry.state = prior.state
            entry.redelivery = prior.redelivery
            continue
        if prior and not snap["reason"].strip():
            entry.generation_error = "更正版缺少核准原因"
            failed.append(entry.person_id)
            continue
        pending.append(
            (
                entry,
                prior,
                changed,
                PayslipVersion(
                    close_id=close_id,
                    person_id=entry.person_id,
                    month=entry.month,
                    version=prior.slip.version + 1 if prior else 1,
                    employee_groups=groups,
                    as_difference=difference,
                    correction_reason=snap["reason"] if prior else "",
                    employee_reason="更正版，已重新核准：" + "、".join(changed) if prior else "",
                    generated_by=user,
                ),
            )
        )
    generated = []
    for offset in range(0, len(pending), 250):
        batch = pending[offset : offset + 250]
        try:
            # 正常按批写入，出现坏行才回退到逐人保存点，避免长时间占用工资月行锁。
            with transaction.atomic():
                PayslipVersion.objects.bulk_create([slip for _, _, _, slip in batch])
        except (DataError, IntegrityError):
            for entry, _, _, slip in batch:
                try:
                    with transaction.atomic():
                        slip.save(force_insert=True)
                except (DataError, IntegrityError):
                    entry.generation_error = "工资条保存失败，请重试"
                    failed.append(entry.person_id)
        for entry, prior, changed, slip in batch:
            if entry.generation_error:
                continue
            entry.slip_id = slip.pk
            entry.state = State.GENERATED
            entry.changed_groups = changed
            entry.redelivery = bool(
                prior and (prior.redelivery or prior.state in {State.DELIVERED, State.DISPUTED})
            )
            generated.append({"previous": prior.slip_id if prior else None, "slip": slip.pk})
    PayslipEligibility.objects.bulk_update(
        entries,
        [
            "fingerprint",
            "as_difference",
            "generation_error",
            "slip",
            "state",
            "changed_groups",
            "redelivery",
        ],
        batch_size=250,
    )
    audit(
        user,
        "payslip.retry_generation" if retry else "payslip.generate",
        "PayrollCloseVersion",
        close_id,
        detail={"generated": len(generated), "versions": generated, "failed": failed},
    )
    return {"count": len(generated)}


@transaction.atomic
def retry_generation(actor, *, close_id, idempotency_key):
    user = require_payroll_permission(actor, MANAGE)
    snap = lock_current(close_id)
    return receipt(
        user,
        close_id,
        idempotency_key,
        "retry-generation",
        {},
        lambda: _issue(user, snap, retry=True),
    )


def resolve_close_id(*, close_id=None, month=None):
    if close_id is not None:
        return close_id
    if not month:
        raise HttpError(422, "请提供工资版本编号或月份")
    snap = snapshot(month)
    if snap:
        return snap["id"]
    raise HttpError(409, "本月暂无有效的工资条记录")


def _period_departments(month, snap=None, calc=None):
    from modules.organization.models import Organization

    names = set(
        PayslipEligibility.objects.filter(month=month)
        .exclude(department="")
        .values_list("department", flat=True)
        .distinct()
    )
    for source in (snap, calc):
        if source:
            for row in source.get("rows") or ():
                dept = (row.get("department") or "").strip()
                if dept:
                    names.add(dept)
    names.update(
        Organization.objects.filter(organization_type="DEPARTMENT", status="ACTIVE")
        .exclude(organization_name="")
        .values_list("organization_name", flat=True)
    )
    return sorted(names)


def period(actor, month):
    from .. import services

    require_any_payroll_permission(actor, VIEW, MANAGE, EXPORT, SUMMARY)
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
            "departments": _period_departments(month, snap=snap),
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
            "departments": _period_departments(month, calc=calc),
        }
    return {
        "month": month,
        "close_id": None,
        "version": None,
        "ready": False,
        "state": draft.state if draft else "COLLECTING",
        "calculation_id": None,
        "departments": _period_departments(month),
    }


@sensitive_variables()
def _trial_ledger(user, month, department, search, employment_status, offset, limit):
    from .. import services

    trial = services.calculated_salary_snapshot(month)
    if not trial or snapshot(month):
        raise HttpError(409, "当月暂无可预览的试算记录")
    query = search.strip().casefold()
    rows = [
        row
        for row in trial["rows"]
        if (not department or row.get("department") == department)
        and (not employment_status or row.get("employment_status") == employment_status)
        and (not query or query in row["name"].casefold() or query in row["employee_no"].casefold())
    ]
    rows.sort(key=lambda row: (row["employee_no"], row["person_id"]))
    audit(user, "payslip.trial_preview", "PayrollCalculation", trial["id"])
    return {
        "count": len(rows),
        "items": [
            {
                "id": row["person_id"],
                "person_id": row["person_id"],
                "employee_no": row["employee_no"],
                "name": row["name"],
                "department": row.get("department") or "",
                "employment_status": row.get("employment_status") or "",
                "close_version": trial["version"],
                "slip_id": None,
                "version": None,
                "state": "TRIAL",
                "trial_groups": project(row)[0],
            }
            for row in rows[offset : offset + limit]
        ],
    }


def ledger(
    actor,
    *,
    month,
    version=None,
    trial=False,
    department="",
    search="",
    employment_status="",
    offset=0,
    limit=30,
):
    user = require_any_payroll_permission(actor, VIEW, MANAGE)
    if trial:
        if version is not None:
            raise HttpError(422, "试算预览不支持正式工资条版本筛选")
        return _trial_ledger(user, month, department, search, employment_status, offset, limit)
    internal = has_payroll_permission(user, MANAGE)
    snap = snapshot(month) if version is None else None
    qs = PayslipEligibility.objects.filter(month=month).select_related("slip")
    if version is not None:
        latest = (
            qs.filter(slip__version=version)
            .order_by("person_id", "-close_version")
            .distinct("person_id")
        )
        qs = qs.filter(pk__in=latest.values("pk"))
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
                "redelivery": e.redelivery,
                "generation_error": e.generation_error,
                "correction_reason": (
                    e.slip.correction_reason if internal else e.slip.employee_reason
                )
                if e.slip
                else "",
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
    audit(user, "payslip.preview", "PayslipVersion", e.slip_id)
    return _view(e.slip)


def reconcile(actor, entry_id):
    from modules.iam.services import user_display_names

    user = require_any_payroll_permission(actor, MANAGE, SUMMARY, SETTLE)
    e = _entry(entry_id)
    q = Q(slip_id=e.slip_id, eligibility__close_version__lte=e.close_version)
    raw_events = [
        (event.pk, event)
        for model in (PayslipDeliveryLog, PayslipDispute)
        for event in model.objects.filter(q)
    ]
    actor_names = user_display_names(event.actor_id for _, event in raw_events if event.actor_id)
    events = [
        (
            pk,
            {
                "action": event.action,
                "actor_id": event.actor_id,
                "actor_name": actor_names.get(event.actor_id, ""),
                "at": event.created_at,
                "note": event.note,
            },
        )
        for pk, event in raw_events
    ]
    audit(user, "payslip.reconcile", "PayslipVersion", e.slip_id)
    return {
        **_view(e.slip),
        "as_difference": e.as_difference if e.as_difference is not None else e.slip.as_difference,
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
            k: format(
                sum((Decimal(r["columns"].get(k) or "0") for r in calc["rows"]), Decimal(0)), ".2f"
            )
            for k in ("AU", "AS", "BA", "BB")
        }
        return {
            "month": month,
            "version": calc["version"],
            "people": len(calc["rows"]),
            "states": {"TRIAL": len(calc["rows"])} if calc["rows"] else {},
            **totals,
        }
    entries = PayslipEligibility.objects.filter(close_id=snap["id"])
    states = Counter(entries.values_list("state", flat=True))
    # 固定整月唯一范围；不开放按姓名/工号/部门筛选或任意下钻。
    totals = {
        k: format(
            sum((Decimal(r["columns"].get(k) or "0") for r in snap["rows"]), Decimal(0)), ".2f"
        )
        for k in ("AU", "AS", "BA", "BB")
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
            delivery_actions = set(
                PayslipDeliveryLog.objects.filter(slip_id=e.slip_id).values_list(
                    "action", flat=True
                )
            )
            if "DELIVERED" in delivery_actions:
                next_state = State.DELIVERED
            elif "EXPORTED" in delivery_actions:
                next_state = State.EXPORTED
            else:
                next_state = State.GENERATED
        model = PayslipDeliveryLog if action == "DELIVERED" else PayslipDispute
        event = model.objects.create(
            eligibility=e, slip_id=e.slip_id, actor=user, action=action, note=note
        )
        e.state = next_state
        if action == "DELIVERED":
            e.redelivery = False
        e.save(update_fields=["state", "redelivery"])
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
