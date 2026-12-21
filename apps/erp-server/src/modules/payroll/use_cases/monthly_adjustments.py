"""只登记五个允许手录的工资项。所有写入口先授权、锁定工资月、校验版本后追加历史。"""

import calendar
import hashlib
import json
import re
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Exists, F, OuterRef, Q
from django.shortcuts import get_object_or_404
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError
from pydantic import ValidationError

from ..models import (
    MonthlyPayrollDraft,
    MonthlySalaryAdjustment,
    PayrollAttendanceCycle,
    PayrollProfileVersion,
)
from ..schemas_monthly_trial import SalaryAdjustmentIn
from .payroll_access import PERM_MANAGE_ADJUSTMENTS, require_payroll_permission
from .payroll_audit import record_payroll_sensitive_audit

FIELDS = {
    "AM": "standby",
    "AQ": "severance",
    "AR": "arrears",
    "AS": "taxable_arrears",
    "AT": "deduction",
}
_TOKEN = re.compile(r"[0-9]{1,12}(?:\.[0-9]{1,8})?|[()+*/-]")


def draft_month(value):
    if type(value) is date and value.day == 1:
        return value
    if not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]{3}-(0[1-9]|1[0-2])", value):
        raise HttpError(422, "归属月必须为 YYYY-MM")
    return date.fromisoformat(f"{value}-01")


def writable_draft(month):
    """调用方须在 atomic 内。以唯一封口周期串行化同月首写；不修改考勤事实。"""
    month = draft_month(month)
    if month < date(2026, 12, 1):
        raise HttpError(409, "仅可修改 2026 年 12 月及以后的工资数据")
    cycle = (
        PayrollAttendanceCycle.objects.select_for_update()
        .filter(month=month, status="SEALED", sealed_at__isnull=False)
        .first()
    )
    if cycle is None:
        raise HttpError(409, "该月考勤尚未封口")
    draft, _ = MonthlyPayrollDraft.objects.select_for_update().get_or_create(cycle=cycle)
    if draft.state == MonthlyPayrollDraft.State.LOCKED:
        raise HttpError(409, "本月工资已归档，不能修改工资草稿或代扣数据")
    return draft


def adjustment_members(draft, person_ids):
    """同一份月度写入范围：封口名单、当月有效薪档，或有准确工号的已发布名单。"""
    requested = set(person_ids)
    found = set(
        draft.cycle.fusion_rows.filter(person_id__in=requested).values_list("person_id", flat=True)
    )
    month = draft.cycle.month
    if pending := requested - found:
        end = month.replace(day=calendar.monthrange(month.year, month.month)[1])
        found.update(
            PayrollProfileVersion.objects.filter(
                profile__person_id__in=pending, effective_from__lte=end, status="EFFECTIVE"
            )
            .filter(Q(effective_to__isnull=True) | Q(effective_to__gte=month))
            .values_list("profile__person_id", flat=True)
        )
    if pending := requested - found:
        from modules.hr.models import Person

        from .monthly_source_releases import published_people

        released_ids, _ = published_people(month)
        found.update(
            Person.objects.filter(
                pk__in=pending.intersection(released_ids), employee_no__isnull=False
            )
            .exclude(employee_no="")
            .values_list("pk", flat=True)
        )
    return found


def _release_withdrawn_snapshot_holds(months) -> None:
    """草稿退回 COLLECTING 时，释放仅由未锁账 CALCULATED_SNAPSHOT 暂占的培训补贴应发。"""
    month_list = [m for m in months if isinstance(m, date)]
    if not month_list:
        return
    from ..models import PayrollTrainingReservation, TrainingSubsidyPayable
    from .salary_source_claims import _promoted_snapshot_close_ids

    reservations = list(
        PayrollTrainingReservation.objects.filter(
            row__close__month__in=month_list,
            row__close__approval_evidence__contains={"mode": "CALCULATED_SNAPSHOT"},
        )
        .exclude(row__close__draft__state="LOCKED")
        .values_list(
            "pk",
            "payable_id",
            "row__close_id",
            "row__close__draft_id",
            "row__close__digest",
        )
    )
    if not reservations:
        return
    promoted = _promoted_snapshot_close_ids(
        [(cid, did, dig) for _, _, cid, did, dig in reservations]
    )
    releasable_pks = [pk for pk, _, cid, _, _ in reservations if cid not in promoted]
    payable_ids = sorted({pid for _, pid, cid, _, _ in reservations if cid not in promoted})
    if releasable_pks:
        PayrollTrainingReservation.objects.filter(pk__in=releasable_pks).delete()
        still_reserved = set(
            PayrollTrainingReservation.objects.filter(payable_id__in=payable_ids).values_list(
                "payable_id", flat=True
            )
        )
        free_payables = [pid for pid in payable_ids if pid not in still_reserved]
        if free_payables:
            TrainingSubsidyPayable.objects.filter(pk__in=free_payables).update(
                downstream_locked_at=None
            )


def touch_draft(draft):
    """仅由同一事务内已取得工资月行锁且真正写入新事实的调用方触发。"""
    draft.revision += 1
    draft.state = MonthlyPayrollDraft.State.COLLECTING
    draft.save(update_fields=("revision", "state"))
    _release_withdrawn_snapshot_holds([draft.cycle.month])


def withdraw_person_calculated_drafts(person_id: int, affected: Q | None = None) -> None:
    """撤回包含该人员的未终审（CALCULATED）试算与快照，保留已归档（LOCKED）月份的原始凭据。"""
    from ..models import PayrollAttendanceFusionRow, PayrollCalculation

    captured = PayrollCalculation.objects.filter(
        draft_id=OuterRef("pk"),
        revision=OuterRef("revision"),
        snapshot__rows__contains=[{"person_id": person_id}],
    )
    in_fusion = PayrollAttendanceFusionRow.objects.filter(
        cycle_id=OuterRef("cycle_id"),
        person_id=person_id,
    )
    in_adjustment = MonthlySalaryAdjustment.objects.filter(
        draft_id=OuterRef("pk"),
        person_id=person_id,
    )
    filters = [
        Exists(captured) | Exists(in_fusion) | Exists(in_adjustment),
    ]
    if affected is not None:
        filters.insert(0, affected)
    qs = MonthlyPayrollDraft.objects.filter(
        *filters,
        state=MonthlyPayrollDraft.State.CALCULATED,
    )
    affected_months = list(qs.values_list("cycle__month", flat=True))
    if affected_months:
        qs.update(state=MonthlyPayrollDraft.State.COLLECTING, revision=F("revision") + 1)
        _release_withdrawn_snapshot_holds(affected_months)


def withdraw_social_fee_month_calculated_drafts(fee_months) -> None:
    """五险实缴导入、对账或逾期划转变化时，撤回引用该费款所属月的未终审（CALCULATED）草稿。"""
    close_cfg = getattr(settings, "PAYROLL_CLOSE_CONFIG", {})
    periods_cfg = close_cfg.get("periods", {}) if isinstance(close_cfg, dict) else {}
    target_months = set()
    for fm in fee_months:
        if type(fm) is not date or fm.day != 1:
            continue
        fm_str = fm.strftime("%Y-%m")
        same_cfg = periods_cfg.get(fm_str, {}) if isinstance(periods_cfg, dict) else {}
        if not isinstance(same_cfg, dict) or same_cfg.get("social_fee_month", fm_str) == fm_str:
            target_months.add(fm)
        prev = (fm - timedelta(days=1)).replace(day=1)
        prev_str = prev.strftime("%Y-%m")
        prev_cfg = periods_cfg.get(prev_str, {}) if isinstance(periods_cfg, dict) else {}
        if isinstance(prev_cfg, dict) and prev_cfg.get("social_fee_month") == fm_str:
            target_months.add(prev)
    if target_months:
        qs = MonthlyPayrollDraft.objects.filter(
            cycle__month__in=target_months,
            state=MonthlyPayrollDraft.State.CALCULATED,
        )
        affected_months = list(qs.values_list("cycle__month", flat=True))
        if affected_months:
            qs.update(state=MonthlyPayrollDraft.State.COLLECTING, revision=F("revision") + 1)
            _release_withdrawn_snapshot_holds(affected_months)


@sensitive_variables()
def _formula_amount(expression):
    # 只支持有界四则算术，不解释 Python、Excel 函数、名称或其他表达式。
    text = expression.strip().replace("×", "*").replace("÷", "/").replace("−", "-")
    tokens = []
    pos = 0
    while pos < len(text):
        if text[pos].isspace():
            pos += 1
            continue
        match = _TOKEN.match(text, pos)
        if not match or len(tokens) >= 64:
            raise ValueError
        tokens.append(match.group())
        pos = match.end()
    i = 0

    def atom(depth):
        nonlocal i
        if depth > 10 or i == len(tokens):
            raise ValueError
        token = tokens[i]
        i += 1
        if token in ("-", "+"):
            result = atom(depth + 1)
            return -result if token == "-" else result
        if token == "(":
            result = expr(0, depth + 1)
            if i >= len(tokens) or tokens[i] != ")":
                raise ValueError
            i += 1
            return result
        if not token[0].isdigit():
            raise ValueError
        return Fraction(Decimal(token))

    def expr(level, depth):
        nonlocal i
        if level == 2:
            return atom(depth)
        a = expr(level + 1, depth)
        while i < len(tokens) and tokens[i] in (("+", "-") if level == 0 else ("*", "/")):
            op = tokens[i]
            i += 1
            b = expr(level + 1, depth)
            if op == "+":
                a += b
            elif op == "-":
                a -= b
            elif op == "*":
                a *= b
            else:
                if not b:
                    raise ValueError
                a /= b
            if max(a.numerator.bit_length(), a.denominator.bit_length()) > 256:
                raise ValueError
        return a

    result = expr(0, 0)
    if i != len(tokens):
        raise ValueError
    return result


@sensitive_variables()
def validated_adjustment(values):
    try:
        data = SalaryAdjustmentIn.model_validate(values)
    except ValidationError:
        raise HttpError(422, "调整项不完整或格式无效，请使用最多两位小数的金额文本") from None
    amounts = {
        k: Decimal(v).quantize(Decimal("0.01")) if v is not None else None
        for k, v in data.amounts.model_dump().items()
    }
    if (
        any(amounts[k] is not None and amounts[k] < 0 for k in ("AM", "AQ", "AR", "AS"))
        or amounts["AT"] > 0
    ):
        raise HttpError(422, "补贴、赔偿及补发金额不能为负。扣款请填负数或 0")
    if any(
        "\x00" in value
        for value in (
            data.reason,
            data.approval_ref,
            data.arrears_formula,
            data.taxable_arrears_formula,
        )
    ):
        raise HttpError(422, "调整依据或计算过程含无效字符")
    if not data.reason.strip() or (amounts["AQ"] and not data.approval_ref.strip()):
        raise HttpError(422, "请填写核对事由；非零离职赔偿必须有审批依据")
    for key, formula in (("AR", data.arrears_formula), ("AS", data.taxable_arrears_formula)):
        try:
            if (amounts[key] or formula.strip()) and _formula_amount(formula) != amounts[key]:
                raise ValueError
        except ValueError:
            label = "补发" if key == "AR" else "补发应报税"
            raise HttpError(422, f"{label}计算过程有误或与金额不一致，未保存") from None
    return data, amounts


def adjustment_snapshot(row):
    return {
        "id": row.pk,
        "person_id": row.person_id,
        "month": row.draft.cycle.month.strftime("%Y-%m"),
        "version": row.version,
        "amounts": {
            k: format(v, ".2f") if (v := getattr(row, field)) is not None else None
            for k, field in FIELDS.items()
        },
        "approval_ref": row.approval_ref,
        "reason": row.reason,
        "arrears_formula": row.arrears_formula,
        "taxable_arrears_formula": row.taxable_arrears_formula,
    }


def adjustment_receipt(actor, revision_id):
    require_payroll_permission(actor, PERM_MANAGE_ADJUSTMENTS)
    return adjustment_snapshot(
        get_object_or_404(
            MonthlySalaryAdjustment.objects.select_related("draft__cycle"), pk=revision_id
        )
    )


@sensitive_variables()
@transaction.atomic
def save_monthly_adjustment(actor, person_id, **values):
    user = require_payroll_permission(actor, PERM_MANAGE_ADJUSTMENTS)
    return _save_adjustment(user, person_id, values)


@sensitive_variables()
def _save_adjustment(user, person_id, values, *, locked_draft=None):
    """仅供已授权、事务内的手录与标准补发表共用。导入调用方只合并 AR、AS。"""
    data, amounts = validated_adjustment(values)
    month = draft_month(data.month)
    canonical = {
        **data.model_dump(mode="json", exclude={"idempotency_key", "amounts"}),
        "person_id": person_id,
        "amounts": {k: format(v, ".2f") if v is not None else None for k, v in amounts.items()},
    }
    digest = hashlib.sha256(
        json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()

    # 拒绝事务并整体回滚，比把请求键冲突当作成功更安全。
    def replay():
        previous = (
            MonthlySalaryAdjustment.objects.select_related("draft__cycle")
            .filter(actor=user, idempotency_key=data.idempotency_key)
            .first()
        )
        if previous and previous.request_digest != digest:
            raise HttpError(409, "幂等键已用于不同调整")
        return adjustment_snapshot(previous) if previous else None

    if previous := replay():
        return previous
    draft = locked_draft if locked_draft is not None else writable_draft(month)
    if draft.cycle.month != month:
        raise HttpError(409, "调整月份与当前工资月份不一致")
    if previous := replay():
        return previous
    if person_id not in adjustment_members(draft, (person_id,)):
        raise HttpError(404, "员工不在本月已核名单内")
    history = MonthlySalaryAdjustment.objects.filter(draft=draft, person_id=person_id)
    current = history.order_by("-version").values_list("version", flat=True).first() or 0
    if current != data.expected_version:
        raise HttpError(409, "该员工调整已更新，请刷新后重新核对")
    try:
        with transaction.atomic():
            row = MonthlySalaryAdjustment.objects.create(
                draft=draft,
                person_id=person_id,
                actor=user,
                version=current + 1,
                idempotency_key=data.idempotency_key,
                request_digest=digest,
                reason=data.reason.strip(),
                approval_ref=data.approval_ref.strip(),
                arrears_formula=data.arrears_formula.strip(),
                taxable_arrears_formula=data.taxable_arrears_formula.strip(),
                **{name: amounts[k] for k, name in FIELDS.items()},
            )
    except IntegrityError:
        if previous := replay():
            return previous
        raise HttpError(409, "核对版本冲突，请刷新") from None
    touch_draft(draft)
    record_payroll_sensitive_audit(
        actor=user,
        action="payroll.monthly_adjustment.revised",
        object_type="monthly_salary_adjustment",
        object_id=row.pk,
        person_id=person_id,
        detail={"version": row.version, "previous_version": current},
        public_action="payroll.monthly_adjustment.revised",
        public_object_type="monthly_salary_adjustment",
        public_after={"draft_id": draft.pk, "version": row.version},
    )
    return adjustment_snapshot(row)
