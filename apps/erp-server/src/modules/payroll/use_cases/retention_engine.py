"""MMOS 2.16.0 薪资体系一期 · 闭环二稳岗补贴 50 天累计出勤引擎（5.3）。

严格遵循 2026-12-14 锁定口径：
1. 适用范围：全部日薪制实习生（线上、线下、小语种全覆盖）；
2. 期初历史累计出勤天数：支持 .xlsx / .csv 批量导入，留存批次与操作人，有错误行整批阻断；
3. 月度新增累计出勤：按月调用闭环三已封口数据接口 `sealed_attendance_fusion_for_month()`，
   统一取「当月总出勤天数（含加班）」，逐月幂等追加并保留来源月明细；
4. 达标次月自动入档：累计出勤在 M 月首次达到 >= 门槛（默认 50 天）时，M 月不享受，
   自 M+1 月 1 日起自动调用闭环一 `set_retention_subsidy_status()` 写入薪资档案生效；
5. 实习留任转全职当月取消：月中办理实习留任转全职时，自转全职当月取消稳岗资格并归档；
6. 离职清零与再入职重算：员工离职归档本段累计并失效档案稳岗状态；再次入职建立新累计段强制从 0 起算；
7. 零耦合边界：仅输出累计天数核算、达标入档与当月达标资格清单导出，不做按出勤折算实发金额。
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
from datetime import date
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Max, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from modules.hr.models import Person, PersonnelChange
from modules.hr.services import payroll_confirmed_exits, payroll_period_assignments
from modules.iam.services import attach_user_names

from ..models import (
    PayrollAttendanceCycle,
    PayrollPersonIdentity,
    PayrollPersonProfile,
    PayrollProfileVersion,
    PayrollRetentionMonthlyLog,
    PayrollRetentionOpeningImportBatch,
    PayrollRetentionTenure,
    PayrollSensitiveAuditLog,
    PayrollSubsidyPolicyChangeLog,
    PayrollSubsidyPolicyConfig,
)
from .attendance_fusion import sealed_attendance_fusion_for_month
from .payroll_access import (
    PERM_MANAGE_SUBSIDY_LEDGERS,
    PERM_VIEW_SUBSIDY_LEDGERS,
    require_payroll_permission,
)
from .payroll_audit import record_payroll_sensitive_audit
from .payroll_identity import canonical_id_number, id_number_digest_for_lookup
from .payroll_profiles import set_retention_subsidy_status
from .subsidy_ledgers import (
    EMPLOYMENT_STATUS_LABELS,
    SHANGHAI,
    _serialize_policy,
    active_assignments_by_person,
    cell_to_exact_text,
    csv_safe_text,
    ensure_subsidy_policies,
    find_column_index,
    fmt_days,
    fmt_money,
    is_daily_intern_person,
    latest_effective_profile_versions,
    month_end_date,
    next_month_start,
    parse_month_start,
    parse_spreadsheet_rows,
    person_department_name,
    person_position_name,
    person_work_location_name,
)

SALARY_LINE_LABELS = {
    "PROJECT": "项目线",
    "FUNCTIONAL": "职能线",
    "MIXED_MID_MONTH": "月中跨线分段",
    "": "—",
}


def _policy_retention() -> PayrollSubsidyPolicyConfig:
    policies = ensure_subsidy_policies()
    return policies[PayrollSubsidyPolicyConfig.PolicyKey.RETENTION_SUBSIDY]


def _retention_policy_change_logs(
    policy: PayrollSubsidyPolicyConfig,
) -> list[PayrollSubsidyPolicyChangeLog]:
    return list(
        PayrollSubsidyPolicyChangeLog.objects.filter(config=policy).order_by("created_at", "pk")
    )


def _snapshot_threshold_amount(
    snap: dict | None, *, fallback_threshold: Decimal, fallback_amount: Decimal
) -> tuple[Decimal, Decimal]:
    if not isinstance(snap, dict):
        return fallback_threshold, fallback_amount
    t_raw = snap.get("threshold_days")
    a_raw = snap.get("monthly_amount")
    try:
        threshold = Decimal(str(t_raw)) if t_raw not in (None, "") else fallback_threshold
    except (InvalidOperation, ValueError):
        threshold = fallback_threshold
    try:
        amount = Decimal(str(a_raw)) if a_raw not in (None, "") else fallback_amount
    except (InvalidOperation, ValueError):
        amount = fallback_amount
    return threshold.quantize(Decimal("0.01")), amount.quantize(Decimal("0.01"))


def _resolve_retention_policy_for_month(
    target_month: date,
    policy: PayrollSubsidyPolicyConfig,
    change_logs: list[PayrollSubsidyPolicyChangeLog],
) -> tuple[Decimal, Decimal]:
    """按目标月份解析生效的稳岗门槛天数与月标准额（§5.3 调整仅作用于生效月及之后月份）。"""
    default_threshold = Decimal("50.00")
    default_amount = Decimal("500.00")
    curr_threshold = (policy.threshold_days or default_threshold).quantize(Decimal("0.01"))
    curr_amount = policy.monthly_amount.quantize(Decimal("0.01"))

    if not change_logs:
        if policy.effective_from_month and target_month < policy.effective_from_month:
            return default_threshold, default_amount
        return curr_threshold, curr_amount

    threshold, amount = _snapshot_threshold_amount(
        change_logs[0].before_snapshot,
        fallback_threshold=default_threshold,
        fallback_amount=default_amount,
    )
    for ch in change_logs:
        after = ch.after_snapshot if isinstance(ch.after_snapshot, dict) else {}
        eff_raw = after.get("effective_from_month")
        if eff_raw:
            try:
                eff_month = parse_month_start(str(eff_raw))
            except HttpError:
                eff_month = timezone.localtime(ch.created_at, SHANGHAI).date().replace(day=1)
        else:
            eff_month = timezone.localtime(ch.created_at, SHANGHAI).date().replace(day=1)
        if target_month >= eff_month:
            threshold, amount = _snapshot_threshold_amount(
                after, fallback_threshold=threshold, fallback_amount=amount
            )

    # 若外部直接修改过 policy 记录且目标月已达到其生效月，采用当前配置值
    if policy.effective_from_month is None or target_month >= policy.effective_from_month:
        last_after = change_logs[-1].after_snapshot
        last_t, last_a = _snapshot_threshold_amount(
            last_after if isinstance(last_after, dict) else None,
            fallback_threshold=threshold,
            fallback_amount=amount,
        )
        if last_t != curr_threshold or last_a != curr_amount:
            threshold, amount = curr_threshold, curr_amount
    return threshold, amount


def _serialize_opening_batch(batch: PayrollRetentionOpeningImportBatch) -> dict:
    status_labels = dict(PayrollRetentionOpeningImportBatch.Status.choices)
    return {
        "id": batch.pk,
        "cutoff_month": batch.cutoff_month.strftime("%Y-%m"),
        "filename": batch.filename or "",
        "file_sha256": batch.file_sha256 or "",
        "row_count": batch.row_count,
        "imported_count": batch.imported_count,
        "error_count": batch.error_count,
        "status": batch.status,
        "status_label": status_labels.get(batch.status, batch.status),
        "errors": batch.errors_json if isinstance(batch.errors_json, list) else [],
        "note": batch.note or "",
        "actor_name": getattr(batch, "actor_name", None),
        "created_at": batch.created_at.isoformat(),
    }


def _serialize_monthly_log(log: PayrollRetentionMonthlyLog) -> dict:
    src_labels = dict(PayrollRetentionMonthlyLog.SourceKind.choices)
    return {
        "id": log.pk,
        "month": log.month.strftime("%Y-%m"),
        "source_kind": log.source_kind,
        "source_kind_label": src_labels.get(log.source_kind, log.source_kind),
        "salary_line": log.salary_line or "",
        "salary_line_label": SALARY_LINE_LABELS.get(log.salary_line or "", log.salary_line or "—"),
        "monthly_days": fmt_days(log.monthly_days),
        "cumulative_before": fmt_days(log.cumulative_before),
        "cumulative_after": fmt_days(log.cumulative_after),
        "triggered_qualified": log.triggered_qualified,
        "note": log.note or "",
    }


def _evaluate_tenure_for_month(tenure: PayrollRetentionTenure, ref_month: date) -> tuple[str, bool]:
    """返回 (目标月展示状态中文标签, 当月是否具备稳岗发放资格)。"""
    if tenure.status == PayrollRetentionTenure.Status.CANCELLED_CONVERSION:
        if (
            tenure.terminated_month
            and ref_month < tenure.terminated_month
            and tenure.effective_month
            and ref_month >= tenure.effective_month
        ):
            return ("历史在效（后续已转全职取消）", True)
        return ("转全职当月取消", False)
    if tenure.status == PayrollRetentionTenure.Status.RESIGNED_RESET:
        return ("离职清零归档", False)
    if tenure.effective_month and ref_month >= tenure.effective_month:
        return ("档案生效中（当月享稳岗）", True)
    if tenure.qualified_month and ref_month == tenure.qualified_month:
        return (
            f"当月首次达标（自 {tenure.effective_month:%Y-%m} 起生效）"
            if tenure.effective_month
            else "当月达标待次月入档",
            False,
        )
    if tenure.qualified_month and ref_month < tenure.qualified_month:
        return ("累计中（未达标）", False)
    return ("累计中", False)


_STRICT_DAYS_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d+)?|\d{1,3}(?:,\d{3})+(?:\.\d+)?)$")


def _parse_strict_days_cell(raw_text: str) -> Decimal | None:
    """严格校验期初累计天数数值格式（合法千分位）与小数精度（最多 4 位）。"""
    text = (raw_text or "").strip()
    if not text or not _STRICT_DAYS_RE.fullmatch(text):
        return None
    try:
        raw_dec = Decimal(text.replace(",", ""))
    except (InvalidOperation, ValueError):
        return None
    if not raw_dec.is_finite():
        return None
    norm = raw_dec.normalize()
    exp = norm.as_tuple().exponent
    if isinstance(exp, int) and exp < -4:
        return None
    if raw_dec > Decimal("99999.9999"):
        return None
    return raw_dec.quantize(Decimal("0.0001"))


def _converted_to_full_time_month(
    person: Person,
    ref_month: date,
    profile_versions: list[PayrollProfileVersion],
    employment_type: str,
    *,
    tenure_start: date | None = None,
) -> date | None:
    """判断原实习生是否在本次任职区间内（tenure_start 至 ref_month 末）办理了「实习留任转全职」。"""
    m_end = month_end_date(ref_month)
    lower_bound = tenure_start or person.hire_date or person.probation_start_date
    # 1. 优先检查闭环一薪资档案版本（INTERN_RETENTION / CONVERSION 变为月薪）
    for ver in sorted(profile_versions, key=lambda v: (v.effective_from, v.version_no)):
        if ver.effective_from > m_end:
            continue
        if lower_bound is not None and ver.effective_from < lower_bound:
            continue
        if (
            ver.change_type
            in {
                PayrollProfileVersion.ChangeType.INTERN_RETENTION,
                PayrollProfileVersion.ChangeType.CONVERSION,
            }
            and ver.p_unit == PayrollProfileVersion.PayUnit.MONTHLY
        ):
            return ver.effective_from.replace(day=1)

    # 2. 检查 HR 异动记录（已生效转正且人员类型变为全职）
    emp_type_raw = (employment_type or "").strip()
    emp_type = emp_type_raw.upper()
    if emp_type == "FULL_TIME" or "全职" in emp_type_raw:
        pcs = list(
            PersonnelChange.objects.filter(
                person_id=person.person_id,
                change_type="PROBATION_CONVERSION",
                status="APPLIED",
            ).order_by("-effective_at")
        )
        in_tenure_pcs: list[date] = []
        for pc in pcs:
            if pc.effective_at:
                eff_date = timezone.localtime(pc.effective_at, SHANGHAI).date()
                if lower_bound is not None and eff_date < lower_bound:
                    continue
                in_tenure_pcs.append(eff_date)
                if eff_date <= m_end:
                    return eff_date.replace(day=1)
        if in_tenure_pcs:
            return None
        return ref_month

    return None


def _sync_profile_retention_safe(
    *,
    person_id: int,
    active: bool,
    amount: Decimal,
    effective_month: date | None,
    cancelled_month: date | None,
    note: str,
    actor,
) -> bool:
    """若员工已建立闭环一个人薪资档案，则通过公开服务同步更新稳岗状态。"""
    if not PayrollPersonProfile.objects.filter(person_id=person_id).exists():
        return False
    set_retention_subsidy_status(
        person_id=person_id,
        active=active,
        amount=amount,
        effective_month=effective_month,
        cancelled_month=cancelled_month,
        clear_qualification=not active and cancelled_month is None,
        note=note,
        actor=actor,
    )
    return True


def _recalculate_tenure_totals(
    tenure: PayrollRetentionTenure,
    *,
    policy: PayrollSubsidyPolicyConfig,
    change_logs: list[PayrollSubsidyPolicyChangeLog],
    ref_month: date,
    actor,
    opening_changed: bool = False,
) -> tuple[bool, bool]:
    """根据期初天数 + 按月已封口出勤日志重算累计天数、达标月与次月入档生效月。

    关键不变量：
    1. 若存在期初截止月 opening_cutoff_month，严格跳过 month <= opening_cutoff_month 的
       SEALED_FUSION 月度日志，防止与期初历史累计重复叠加；
    2. 严格尊重政策 effective_from_month：已在旧政策下达标的历史记录（qualified_month
       早于新政策生效月）绝不因后续调高门槛被回溯撤销；各月份按当月生效门槛判定；
    3. 若后续生效新的月标准额，已达标任职段同步更新档案标准额。

    返回 (newly_qualified, synced_to_profile)。
    """
    logs_qs = tenure.monthly_logs.filter(
        source_kind=PayrollRetentionMonthlyLog.SourceKind.SEALED_FUSION
    )
    # 旧版重放可能已把入职前的日志写入新段。保留原始记录，重算时仅计本段出勤。
    opening_before_hire = bool(
        tenure.opening_cutoff_month is not None
        and tenure.hire_date_snapshot is not None
        and month_end_date(tenure.opening_cutoff_month) < tenure.hire_date_snapshot
    )
    if tenure.hire_date_snapshot:
        logs_qs = logs_qs.filter(month__gte=tenure.hire_date_snapshot.replace(day=1))
    if tenure.opening_cutoff_month is not None and not opening_before_hire:
        logs_qs = logs_qs.filter(month__gt=tenure.opening_cutoff_month)
    logs = list(logs_qs.order_by("month", "pk"))

    running = Decimal("0.0000") if opening_before_hire else tenure.opening_days
    prev_qualified_month = tenure.qualified_month
    prev_threshold_snapshot = tenure.threshold_days_snapshot
    prev_monthly_amount = tenure.monthly_standard_amount

    # 调高门槛不撤销历史达标。期初事实更正时，按各月当时的门槛重新判定。
    locked_historical_qualification = bool(
        not opening_changed
        and prev_qualified_month is not None
        and policy.effective_from_month is not None
        and prev_qualified_month < policy.effective_from_month
    )
    first_qualified_month: date | None = (
        prev_qualified_month if locked_historical_qualification else None
    )
    qualified_threshold: Decimal | None = (
        prev_threshold_snapshot if locked_historical_qualification else None
    )

    # 若期初导入本身已达到期初截止月对应政策门槛，按期初截止月计达标月（次月 1 日生效）
    if (
        first_qualified_month is None
        and tenure.opening_cutoff_month is not None
        and not opening_before_hire
    ):
        opening_threshold, _ = _resolve_retention_policy_for_month(
            tenure.opening_cutoff_month, policy, change_logs
        )
        if running >= opening_threshold:
            first_qualified_month = tenure.opening_cutoff_month
            qualified_threshold = opening_threshold

    for log in logs:
        before = running
        after = before + log.monthly_days
        month_threshold, _ = _resolve_retention_policy_for_month(log.month, policy, change_logs)
        triggered = False
        if first_qualified_month is None and after >= month_threshold:
            first_qualified_month = log.month
            qualified_threshold = month_threshold
            triggered = True
        elif locked_historical_qualification and log.month == prev_qualified_month:
            triggered = True
        if (
            log.cumulative_before != before
            or log.cumulative_after != after
            or log.triggered_qualified != triggered
        ):
            log.cumulative_before = before
            log.cumulative_after = after
            log.triggered_qualified = triggered
            log.save(
                update_fields=[
                    "cumulative_before",
                    "cumulative_after",
                    "triggered_qualified",
                    "updated_at",
                ]
            )
        running = after

    ref_threshold, ref_monthly_amount = _resolve_retention_policy_for_month(
        ref_month, policy, change_logs
    )
    tenure.cumulative_days = running
    tenure.threshold_days_snapshot = (
        qualified_threshold if qualified_threshold is not None else ref_threshold
    )
    tenure.monthly_standard_amount = ref_monthly_amount
    newly_qualified = False
    synced_to_profile = False

    if first_qualified_month is not None:
        eff_month = next_month_start(first_qualified_month)
        effective_month_changed = tenure.effective_month != eff_month
        if prev_qualified_month is None:
            newly_qualified = True
        tenure.qualified_month = first_qualified_month
        tenure.effective_month = eff_month
        today_month = timezone.localtime(timezone.now(), SHANGHAI).date().replace(day=1)
        std_month = max(ref_month, eff_month)
        _, eff_monthly_amount = _resolve_retention_policy_for_month(std_month, policy, change_logs)
        tenure.monthly_standard_amount = eff_monthly_amount
        amount_changed = prev_monthly_amount != eff_monthly_amount

        # 达标次月（M+1 月 1 日）自动写入闭环一个人薪资档案生效（M 月不享受）；标准额变更时联动同步
        if tenure.synced_to_profile_at is None or effective_month_changed or amount_changed:
            used_threshold = qualified_threshold or ref_threshold
            synced = _sync_profile_retention_safe(
                person_id=tenure.person_id,
                active=True,
                amount=eff_monthly_amount,
                effective_month=eff_month,
                cancelled_month=None,
                note=(
                    f"{first_qualified_month:%Y-%m} 累计总出勤达 {fmt_days(running)} 天"
                    f"（门槛 {fmt_days(used_threshold)} 天），"
                    f"自 {eff_month:%Y-%m}-01 起稳岗补贴生效"
                    f"（标准 {fmt_money(eff_monthly_amount)} 元/月）"
                ),
                actor=actor,
            )
            if synced:
                tenure.synced_to_profile_at = timezone.now()
                synced_to_profile = True

        tenure.status = (
            PayrollRetentionTenure.Status.ACTIVE_IN_PROFILE
            if tenure.synced_to_profile_at is not None and today_month >= eff_month
            else PayrollRetentionTenure.Status.QUALIFIED_PENDING_NEXT_MONTH
        )
    else:
        if tenure.synced_to_profile_at is not None:
            synced_to_profile = _sync_profile_retention_safe(
                person_id=tenure.person_id,
                active=False,
                amount=ref_monthly_amount,
                effective_month=None,
                cancelled_month=None,
                note=f"{ref_month:%Y-%m} 重算累计 {fmt_days(running)} 天，未达标撤销稳岗资格",
                actor=actor,
            )
            tenure.synced_to_profile_at = None
        tenure.qualified_month = None
        tenure.effective_month = None
        tenure.status = PayrollRetentionTenure.Status.ACCUMULATING

    tenure.version += 1
    tenure.save()
    return newly_qualified, synced_to_profile


def _get_or_create_current_tenure(
    person: Person, *, threshold_days: Decimal, monthly_amount: Decimal
) -> tuple[PayrollRetentionTenure, bool]:
    """获取当前有效任职段；若历史仅存离职清零段且员工重新在职，则建新段从 0 起算。"""
    current = (
        PayrollRetentionTenure.objects.select_for_update()
        .filter(person=person, is_current=True)
        .first()
    )
    if current is not None:
        return current, False

    max_seq = (
        PayrollRetentionTenure.objects.filter(person=person).aggregate(mx=Max("tenure_seq"))["mx"]
        or 0
    )
    rehire_created = max_seq > 0
    tenure = PayrollRetentionTenure.objects.create(
        person=person,
        tenure_seq=max_seq + 1,
        status=PayrollRetentionTenure.Status.ACCUMULATING,
        is_current=True,
        opening_days=Decimal("0.0000"),
        cumulative_days=Decimal("0.0000"),
        threshold_days_snapshot=threshold_days,
        monthly_standard_amount=monthly_amount,
        hire_date_snapshot=person.hire_date or person.probation_start_date,
    )
    return tenure, rehire_created


@transaction.atomic
def import_retention_opening_days(
    actor,
    *,
    cutoff_month: str,
    filename: str,
    raw_bytes: bytes,
    note: str = "",
) -> dict:
    """期初历史累计出勤天数批量导入（.xlsx / .csv），有校验错误行整批阻断落库。"""
    user = require_payroll_permission(actor, PERM_MANAGE_SUBSIDY_LEDGERS)
    cut_month = parse_month_start(cutoff_month)
    file_sha = hashlib.sha256(raw_bytes).hexdigest()
    headers, data_rows = parse_spreadsheet_rows(filename, raw_bytes)

    emp_col = find_column_index(headers, ("员工编号", "工号", "employee_no"))
    id_col = find_column_index(headers, ("身份证号", "证件号码", "身份证", "id_number"))
    name_col = find_column_index(headers, ("姓名", "员工姓名", "name"))
    days_col = find_column_index(
        headers,
        ("期初累计", "历史累计", "累计出勤", "出勤天数", "days"),
        exclude=("应出勤", "门槛"),
    )
    note_col = find_column_index(headers, ("备注", "说明", "note"))

    if emp_col is None and id_col is None:
        raise HttpError(422, "模板缺少「员工编号」或「身份证号」列，请核对表头后重试")
    if days_col is None:
        raise HttpError(422, "模板缺少「期初累计出勤天数」列，请核对表头后重试")

    all_people = list(
        Person.objects.select_related("position", "organization", "work_location_ref")
    )
    person_by_emp = {
        (p.employee_no or "").strip().upper(): p
        for p in all_people
        if (p.employee_no or "").strip()
    }
    person_by_digest: dict[str, Person] = {}
    id_digest_by_person_id: dict[int, str] = {}
    for ident in PayrollPersonIdentity.objects.select_related("person"):
        if ident.id_number_digest:
            person_by_digest[ident.id_number_digest] = ident.person
            id_digest_by_person_id[ident.person_id] = ident.id_number_digest

    all_pids = [p.person_id for p in all_people]
    latest_vers = latest_effective_profile_versions(all_pids, as_of=month_end_date(cut_month))
    assignments_by_pid = active_assignments_by_person(all_pids)

    errors: list[dict] = []
    parsed_rows: list[dict] = []
    seen_person_ids: set[int] = set()

    def _cell(row_vals: list[object], idx: int | None) -> str:
        if idx is None or idx >= len(row_vals):
            return ""
        return cell_to_exact_text(row_vals[idx])

    for row_num, row in data_rows:
        emp_no = _cell(row, emp_col).upper()
        id_raw = canonical_id_number(_cell(row, id_col))
        name_val = _cell(row, name_col)
        days_raw = _cell(row, days_col)
        row_note = _cell(row, note_col)

        if not emp_no and not id_raw:
            errors.append({"row": row_num, "reason": "员工编号与身份证号同时为空"})
            continue

        person: Person | None = None
        if emp_no:
            person = person_by_emp.get(emp_no)
            if person is None:
                errors.append({"row": row_num, "reason": f"员工编号 {emp_no} 在人员主库中不存在"})
                continue
        if id_raw:
            digest = id_number_digest_for_lookup(id_raw)
            if digest is None:
                if person is None:
                    errors.append(
                        {"row": row_num, "reason": "系统未配置证件摘要密钥，请提供员工编号"}
                    )
                    continue
            else:
                id_person = person_by_digest.get(digest)
                if person is None:
                    person = id_person
                    if person is None:
                        errors.append({"row": row_num, "reason": "身份证号未匹配到人员主库记录"})
                        continue
                elif id_person is not None and id_person.person_id != person.person_id:
                    errors.append({"row": row_num, "reason": f"员工编号 {emp_no} 与身份证号不一致"})
                    continue
                else:
                    expected_digest = id_digest_by_person_id.get(person.person_id)
                    if expected_digest and expected_digest != digest:
                        errors.append(
                            {
                                "row": row_num,
                                "reason": f"员工编号 {emp_no} 与其已登记身份证号不一致",
                            }
                        )
                        continue

        assert person is not None
        if name_val and (person.name or "").strip() and name_val != (person.name or "").strip():
            errors.append(
                {
                    "row": row_num,
                    "reason": (
                        f"姓名不一致：文件为「{name_val}」，"
                        f"主库工号 {person.employee_no or emp_no} 对应「{person.name}」"
                    ),
                }
            )
            continue

        if (person.employment_status or "").strip() == Person.EmploymentStatus.LEFT:
            errors.append(
                {
                    "row": row_num,
                    "reason": (
                        f"员工 {person.employee_no or person.name} 已离职，不可导入在职期初累计"
                    ),
                }
            )
            continue

        assignment = assignments_by_pid.get(person.person_id)
        hire_d = (
            person.hire_date
            or person.probation_start_date
            or (assignment.effective_from if assignment is not None else None)
        )
        if hire_d is not None and month_end_date(cut_month) < hire_d:
            errors.append(
                {
                    "row": row_num,
                    "reason": (
                        f"员工 {person.employee_no or person.name} 本次入职日期"
                        f"（{hire_d:%Y-%m-%d}）晚于期初截止月 {cut_month:%Y-%m}，"
                        "不可将入职前期初天数计入本次任职"
                    ),
                }
            )
            continue

        if not is_daily_intern_person(person, latest_vers, assignment):
            errors.append(
                {
                    "row": row_num,
                    "reason": (
                        f"员工 {person.employee_no or person.name} 非日薪制实习生，"
                        "不属于稳岗补贴适用范围"
                    ),
                }
            )
            continue

        if person.person_id in seen_person_ids:
            errors.append(
                {
                    "row": row_num,
                    "reason": f"文件内员工 {person.employee_no or person.name} 重复出现",
                }
            )
            continue
        seen_person_ids.add(person.person_id)

        days_dec = _parse_strict_days_cell(days_raw)
        if days_dec is None:
            errors.append({"row": row_num, "reason": f"累计出勤天数格式或精度无效：{days_raw}"})
            continue
        if days_dec < 0:
            errors.append({"row": row_num, "reason": "期初累计出勤天数不能为负数"})
            continue

        parsed_rows.append({"person": person, "days": days_dec, "note": row_note[:500]})

    if errors:
        batch = PayrollRetentionOpeningImportBatch.objects.create(
            cutoff_month=cut_month,
            filename=(filename or "")[:255],
            file_sha256=file_sha,
            row_count=len(data_rows),
            imported_count=0,
            error_count=len(errors),
            status=PayrollRetentionOpeningImportBatch.Status.BLOCKED_ERRORS,
            errors_json=errors[:200],
            note=(note or "").strip()[:500],
            actor=user,
        )
        record_payroll_sensitive_audit(
            actor=user,
            action="payroll_retention.opening_imported",
            object_type="payroll_retention_opening_batch",
            object_id=batch.pk,
            reason=f"导入稳岗期初累计存在 {len(errors)} 条异常，已整批阻断",
            export_sha256=file_sha,
            detail={"cutoff_month": cut_month.strftime("%Y-%m"), "error_count": len(errors)},
            public_action="payroll_retention.opening_imported",
            public_object_type="payroll_retention_tenure",
            public_after={"batch_id": batch.pk, "error_count": len(errors), "status": batch.status},
        )
        attach_user_names([batch], id_field="actor_id", name_field="actor_name")
        return _serialize_opening_batch(batch)

    policy = _policy_retention()
    change_logs = _retention_policy_change_logs(policy)
    threshold, monthly_amt = _resolve_retention_policy_for_month(cut_month, policy, change_logs)

    batch = PayrollRetentionOpeningImportBatch.objects.create(
        cutoff_month=cut_month,
        filename=(filename or "")[:255],
        file_sha256=file_sha,
        row_count=len(data_rows),
        imported_count=len(parsed_rows),
        error_count=0,
        status=PayrollRetentionOpeningImportBatch.Status.SUCCEEDED,
        errors_json=[],
        note=(note or "").strip()[:500],
        actor=user,
    )

    for item in parsed_rows:
        person = item["person"]
        tenure, _ = _get_or_create_current_tenure(
            person, threshold_days=threshold, monthly_amount=monthly_amt
        )
        opening_changed = (
            tenure.opening_days != item["days"] or tenure.opening_cutoff_month != cut_month
        )
        tenure.opening_days = item["days"]
        tenure.opening_cutoff_month = cut_month
        tenure.opening_import_batch = batch
        tenure.save(
            update_fields=[
                "opening_days",
                "opening_cutoff_month",
                "opening_import_batch",
                "updated_at",
            ]
        )

        # 重导不同截止月的期初余额时，清理旧截止月的孤儿 OPENING_IMPORT 日志
        PayrollRetentionMonthlyLog.objects.filter(
            tenure=tenure,
            source_kind=PayrollRetentionMonthlyLog.SourceKind.OPENING_IMPORT,
        ).exclude(month=cut_month).delete()

        PayrollRetentionMonthlyLog.objects.update_or_create(
            tenure=tenure,
            month=cut_month,
            source_kind=PayrollRetentionMonthlyLog.SourceKind.OPENING_IMPORT,
            defaults={
                "salary_line": "",
                "monthly_days": item["days"],
                "cumulative_before": Decimal("0.0000"),
                "cumulative_after": item["days"],
                "triggered_qualified": item["days"] >= threshold,
                "note": item["note"] or f"截至 {cut_month:%Y-%m} 期初历史累计导入",
            },
        )
        _recalculate_tenure_totals(
            tenure,
            policy=policy,
            change_logs=change_logs,
            ref_month=cut_month,
            actor=user,
            opening_changed=opening_changed,
        )

    record_payroll_sensitive_audit(
        actor=user,
        action="payroll_retention.opening_imported",
        object_type="payroll_retention_opening_batch",
        object_id=batch.pk,
        reason=f"导入截至 {cut_month:%Y-%m} 稳岗期初累计出勤 {len(parsed_rows)} 人",
        export_sha256=file_sha,
        detail={
            "cutoff_month": cut_month.strftime("%Y-%m"),
            "filename": batch.filename,
            "imported_count": len(parsed_rows),
        },
        public_action="payroll_retention.opening_imported",
        public_object_type="payroll_retention_tenure",
        public_after={
            "batch_id": batch.pk,
            "cutoff_month": cut_month.strftime("%Y-%m"),
            "imported_count": len(parsed_rows),
            "status": batch.status,
        },
    )
    attach_user_names([batch], id_field="actor_id", name_field="actor_name")
    return _serialize_opening_batch(batch)


def get_retention_opening_batch(actor, batch_id: int) -> dict:
    require_payroll_permission(actor, PERM_VIEW_SUBSIDY_LEDGERS)
    batch = get_object_or_404(PayrollRetentionOpeningImportBatch, pk=batch_id)
    attach_user_names([batch], id_field="actor_id", name_field="actor_name")
    return _serialize_opening_batch(batch)


@transaction.atomic
def sync_retention_month(actor, *, month: str) -> dict:
    """按月从闭环三已封口双线考勤底表累加日薪实习生总出勤（含加班），并自动执行：
    - 离职清零归档（+ 再次入职建新段从 0 起算）；
    - 实习留任转全职当月取消稳岗（同步闭环一档案）；
    - 累计满门槛（默认 50 天）当月标记达标，自次月 1 日自动入档闭环一个人薪资档案。
    """
    user = require_payroll_permission(actor, PERM_MANAGE_SUBSIDY_LEDGERS)
    ref_month = parse_month_start(month)
    sealed_rows = sealed_attendance_fusion_for_month(ref_month)
    if not sealed_rows:
        cycle_exists = PayrollAttendanceCycle.objects.filter(
            month=ref_month, status=PayrollAttendanceCycle.Status.SEALED
        ).exists()
        if not cycle_exists:
            raise HttpError(
                409,
                f"{ref_month:%Y-%m} 双线考勤尚未封口，"
                "请先在「双线考勤预检与融合」完成封口后再执行稳岗累加",
            )

    policy = _policy_retention()
    change_logs = _retention_policy_change_logs(policy)
    threshold, monthly_amt = _resolve_retention_policy_for_month(ref_month, policy, change_logs)

    # 收集所有相关人员：闭环三已封口人员 + 已有当前稳岗任职段人员 + 在职日薪实习生
    existing_tenure_person_ids = set(
        PayrollRetentionTenure.objects.filter(is_current=True).values_list("person_id", flat=True)
    )
    candidate_person_ids = set(sealed_rows.keys()) | existing_tenure_person_ids
    people = list(
        Person.objects.filter(
            Q(person_id__in=candidate_person_ids)
            | (Q(person_type="INTERNAL") & ~Q(employment_status=Person.EmploymentStatus.LEFT))
        )
        .select_related("position", "organization", "work_location_ref")
        .distinct()
    )
    all_pids = [p.person_id for p in people]
    m_end = month_end_date(ref_month)
    latest_vers = latest_effective_profile_versions(all_pids, as_of=m_end)
    period_assignments = payroll_period_assignments(all_pids, ref_month, m_end)
    exits = payroll_confirmed_exits(all_pids)
    assignments_by_pid = active_assignments_by_person(all_pids)
    # 同时包含 EFFECTIVE 与 SUPERSEDED，防止同月转正后调薪导致原版本被替代而漏检
    versions_by_person: dict[int, list[PayrollProfileVersion]] = {}
    for ver in PayrollProfileVersion.objects.filter(
        profile__person_id__in=all_pids,
        status__in=(
            PayrollProfileVersion.Status.EFFECTIVE,
            PayrollProfileVersion.Status.SUPERSEDED,
        ),
    ).select_related("profile"):
        versions_by_person.setdefault(ver.profile.person_id, []).append(ver)

    resignations_by_person: dict[int, list[date]] = {}
    for pc in PersonnelChange.objects.filter(
        person_id__in=all_pids,
        change_type="RESIGNATION",
        status="APPLIED",
        effective_at__isnull=False,
    ):
        r_date = timezone.localtime(pc.effective_at, SHANGHAI).date()
        if r_date <= m_end:
            resignations_by_person.setdefault(pc.person_id, []).append(r_date)

    # 预加载已归档离职清零段的最晚终止边界，避免无入职日期人员重复同步时反复触发清零
    prior_reset_boundary_by_person: dict[int, date] = {}
    for prev_t in PayrollRetentionTenure.objects.filter(
        person_id__in=all_pids,
        status=PayrollRetentionTenure.Status.RESIGNED_RESET,
        is_current=False,
    ):
        boundary = (
            month_end_date(prev_t.terminated_month)
            if prev_t.terminated_month is not None
            else timezone.localtime(prev_t.updated_at, SHANGHAI).date()
        )
        prev_max = prior_reset_boundary_by_person.get(prev_t.person_id)
        if prev_max is None or boundary > prev_max:
            prior_reset_boundary_by_person[prev_t.person_id] = boundary

    processed_count = 0
    newly_qualified_count = 0
    synced_to_profile_count = 0
    cancelled_conversion_count = 0
    resigned_reset_count = 0
    rehire_new_tenure_count = 0

    for person in people:
        pid = person.person_id
        emp_status = (person.employment_status or "").strip()
        assignment = assignments_by_pid.get(pid)
        current_tenure = (
            PayrollRetentionTenure.objects.select_for_update()
            .filter(person=person, is_current=True)
            .first()
        )
        latest_hire = person.hire_date or person.probation_start_date
        snapshot_hire = current_tenure.hire_date_snapshot if current_tenure else None
        prior_reset_boundary = prior_reset_boundary_by_person.get(pid)
        # 封口数据只有月合计。重跑旧月不能触发新段的清零、建段或累加，同月复聘仍按当月处理。
        start = max((d for d in (latest_hire, snapshot_hire) if d), default=prior_reset_boundary)
        if start and start > m_end:
            continue
        assignments = period_assignments.get(pid)
        employment_type = (
            assignments[-1]["employment_type"] if assignments else None
        ) or person.employment_type
        # 有确切离职日时按最后工作月归档，历史重算不得把离职提前到所算月份。
        exit_date = exits.get(pid)
        if emp_status == Person.EmploymentStatus.LEFT and not (exit_date and exit_date > m_end):
            exit_month = exit_date.replace(day=1) if exit_date else ref_month
            if current_tenure is not None and current_tenure.status not in {
                PayrollRetentionTenure.Status.RESIGNED_RESET,
                PayrollRetentionTenure.Status.CANCELLED_CONVERSION,
            }:
                current_tenure.status = PayrollRetentionTenure.Status.RESIGNED_RESET
                current_tenure.is_current = False
                current_tenure.terminated_month = exit_month
                current_tenure.termination_reason = (
                    "员工已离职，归档本段累计并失效稳岗补贴（再入职须从 0 重算）"
                )
                current_tenure.version += 1
                current_tenure.save()
                _sync_profile_retention_safe(
                    person_id=pid,
                    active=False,
                    amount=monthly_amt,
                    effective_month=None,
                    cancelled_month=exit_month,
                    note=f"员工离职（{exit_month:%Y-%m}），稳岗补贴自动失效并清零归档",
                    actor=user,
                )
                resigned_reset_count += 1
                processed_count += 1
            continue

        # 情况 1.5：同周期离职再入职 → 强制归档旧段清零，随后从 0 建新段
        if current_tenure is not None and current_tenure.status not in {
            PayrollRetentionTenure.Status.RESIGNED_RESET,
            PayrollRetentionTenure.Status.CANCELLED_CONVERSION,
        }:
            hire_advanced = bool(
                current_tenure.hire_date_snapshot is not None
                and latest_hire is not None
                and latest_hire > current_tenure.hire_date_snapshot
            )
            tenure_created_date = timezone.localtime(current_tenure.created_at, SHANGHAI).date()
            if current_tenure.hire_date_snapshot is not None:
                resign_floor = (
                    max(current_tenure.hire_date_snapshot, prior_reset_boundary)
                    if prior_reset_boundary is not None
                    else current_tenure.hire_date_snapshot
                )
            else:
                # 无入职日期时仅认晚于当前段创建日及历史离职清零边界的新离职记录，防死循环
                resign_floor = (
                    max(tenure_created_date, prior_reset_boundary)
                    if prior_reset_boundary is not None
                    else tenure_created_date
                )
            resign_dates = sorted(resignations_by_person.get(pid, []))
            resign_after_tenure = [rd for rd in resign_dates if resign_floor < rd <= m_end]
            resigned_and_rehired = hire_advanced or bool(
                resign_after_tenure
                and (latest_hire is None or resign_after_tenure[-1] <= latest_hire)
            )
            if resigned_and_rehired:
                term_month = (
                    resign_after_tenure[-1].replace(day=1) if resign_after_tenure else ref_month
                )
                current_tenure.status = PayrollRetentionTenure.Status.RESIGNED_RESET
                current_tenure.is_current = False
                current_tenure.terminated_month = term_month
                current_tenure.termination_reason = (
                    "检测到同周期离职后再入职，旧任职段自动归档清零，新任职段强制从 0 重算"
                )
                current_tenure.version += 1
                current_tenure.save()
                _sync_profile_retention_safe(
                    person_id=pid,
                    active=False,
                    amount=monthly_amt,
                    effective_month=None,
                    cancelled_month=term_month,
                    note=f"员工离职再入职（{term_month:%Y-%m}），旧任职段稳岗补贴归档清零",
                    actor=user,
                )
                resigned_reset_count += 1
                current_tenure = None

        # 情况 2：原实习生办理「实习留任转全职」→ 转全职当月即取消稳岗并归档
        if current_tenure is not None and current_tenure.status not in {
            PayrollRetentionTenure.Status.CANCELLED_CONVERSION,
            PayrollRetentionTenure.Status.RESIGNED_RESET,
        }:
            conv_floor = current_tenure.hire_date_snapshot or latest_hire or prior_reset_boundary
            conv_month = _converted_to_full_time_month(
                person,
                ref_month,
                versions_by_person.get(pid, []),
                employment_type,
                tenure_start=conv_floor,
            )
            if conv_month is not None and conv_month <= ref_month:
                current_tenure.status = PayrollRetentionTenure.Status.CANCELLED_CONVERSION
                current_tenure.is_current = False
                current_tenure.terminated_month = conv_month
                current_tenure.termination_reason = (
                    f"{conv_month:%Y-%m} 办理实习留任转全职，稳岗补贴自转全职当月起取消并归档"
                )
                current_tenure.version += 1
                current_tenure.save()
                _sync_profile_retention_safe(
                    person_id=pid,
                    active=False,
                    amount=monthly_amt,
                    effective_month=None,
                    cancelled_month=conv_month,
                    note=f"{conv_month:%Y-%m} 实习留任转全职，稳岗补贴自当月起取消",
                    actor=user,
                )
                cancelled_conversion_count += 1
                processed_count += 1
                continue

        # 情况 3：在职日薪实习生（含离职后再入职的日薪实习生）
        if not is_daily_intern_person(
            person, latest_vers, assignment, employment_type=employment_type
        ):
            continue

        fusion_row = sealed_rows.get(pid)
        if fusion_row is None and current_tenure is None:
            continue

        # 若为离职后再次入职则自动新建第 N+1 段任职从 0 起算
        tenure, rehire_created = _get_or_create_current_tenure(
            person, threshold_days=threshold, monthly_amount=monthly_amt
        )
        if rehire_created:
            rehire_new_tenure_count += 1

        # 严格跳过 month <= opening_cutoff_month，严禁将期初已含月份再次叠加
        if fusion_row is not None and (
            tenure.opening_cutoff_month is None or ref_month > tenure.opening_cutoff_month
        ):
            # 统一取当月总出勤天数（含加班）：项目线=出勤总天数，职能线=工作日出勤+折算加班
            month_days = Decimal(str(fusion_row["total_attendance_days"])).quantize(
                Decimal("0.0001")
            )
            if month_days < 0:
                month_days = Decimal("0.0000")
            PayrollRetentionMonthlyLog.objects.update_or_create(
                tenure=tenure,
                month=ref_month,
                source_kind=PayrollRetentionMonthlyLog.SourceKind.SEALED_FUSION,
                defaults={
                    "salary_line": str(fusion_row.get("salary_line") or ""),
                    "monthly_days": month_days,
                    "note": (
                        f"来自 {ref_month:%Y-%m} 已封口双线融合底表"
                        f"（总出勤含加班 {fmt_days(month_days)} 天）"
                    ),
                },
            )

        newly_qual, synced_prof = _recalculate_tenure_totals(
            tenure,
            policy=policy,
            change_logs=change_logs,
            ref_month=ref_month,
            actor=user,
        )
        if newly_qual:
            newly_qualified_count += 1
        if synced_prof:
            synced_to_profile_count += 1
        processed_count += 1

    log = record_payroll_sensitive_audit(
        actor=user,
        action="payroll_retention.month_synced",
        object_type="payroll_retention_sync",
        object_id=ref_month.strftime("%Y-%m"),
        reason=f"执行 {ref_month:%Y-%m} 稳岗 50 天累计核算与达标次月入档",
        detail={
            "month": ref_month.strftime("%Y-%m"),
            "processed_count": processed_count,
            "newly_qualified_count": newly_qualified_count,
            "synced_to_profile_count": synced_to_profile_count,
            "cancelled_conversion_count": cancelled_conversion_count,
            "resigned_reset_count": resigned_reset_count,
            "rehire_new_tenure_count": rehire_new_tenure_count,
        },
        public_action="payroll_retention.month_synced",
        public_object_type="payroll_retention_tenure",
        public_after={
            "month": ref_month.strftime("%Y-%m"),
            "processed_count": processed_count,
            "qualified_count": newly_qualified_count,
            "cancelled_count": cancelled_conversion_count,
            "resigned_reset_count": resigned_reset_count,
        },
    )
    return {
        "month": ref_month.strftime("%Y-%m"),
        "processed_count": processed_count,
        "newly_qualified_count": newly_qualified_count,
        "synced_to_profile_count": synced_to_profile_count,
        "cancelled_conversion_count": cancelled_conversion_count,
        "resigned_reset_count": resigned_reset_count,
        "rehire_new_tenure_count": rehire_new_tenure_count,
        "audit_log_id": log.pk,
    }


def get_retention_sync_audit_replay(actor, audit_log_id: int) -> dict:
    require_payroll_permission(actor, PERM_VIEW_SUBSIDY_LEDGERS)
    log = get_object_or_404(
        PayrollSensitiveAuditLog, pk=audit_log_id, action="payroll_retention.month_synced"
    )
    d = log.detail_json if isinstance(log.detail_json, dict) else {}
    return {
        "month": str(d.get("month") or ""),
        "processed_count": int(d.get("processed_count") or 0),
        "newly_qualified_count": int(d.get("newly_qualified_count") or 0),
        "synced_to_profile_count": int(d.get("synced_to_profile_count") or 0),
        "cancelled_conversion_count": int(d.get("cancelled_conversion_count") or 0),
        "resigned_reset_count": int(d.get("resigned_reset_count") or 0),
        "rehire_new_tenure_count": int(d.get("rehire_new_tenure_count") or 0),
        "audit_log_id": log.pk,
    }


def list_retention_tenures(actor, *, month: str, status: str = "", keyword: str = "") -> dict:
    require_payroll_permission(actor, PERM_VIEW_SUBSIDY_LEDGERS)
    ref_month = parse_month_start(month)
    policy = _policy_retention()
    attach_user_names([policy], id_field="updated_by_id", name_field="updated_by_name")
    sealed_available = PayrollAttendanceCycle.objects.filter(
        month=ref_month, status=PayrollAttendanceCycle.Status.SEALED
    ).exists()

    # 展示每人最新一段任职（无当前段时展示最近归档段，便于查转全职取消或离职清零）
    all_tenures = list(
        PayrollRetentionTenure.objects.select_related(
            "person", "person__organization", "person__position", "person__work_location_ref"
        ).order_by("person_id", "-is_current", "-tenure_seq")
    )
    latest_by_person: dict[int, PayrollRetentionTenure] = {}
    for t in all_tenures:
        if t.person_id not in latest_by_person:
            latest_by_person[t.person_id] = t

    tenures = list(latest_by_person.values())
    tenure_pids = [t.person_id for t in tenures]
    assignments_by_pid = active_assignments_by_person(tenure_pids)
    profiles_by_person = {
        prof.person_id: prof
        for prof in PayrollPersonProfile.objects.filter(person_id__in=tenure_pids)
    }

    status_labels = dict(PayrollRetentionTenure.Status.choices)
    kw = (keyword or "").strip().lower()
    items: list[dict] = []
    accumulating_count = 0
    qualified_pending_count = 0
    active_for_month_count = 0
    cancelled_or_reset_count = 0

    for t in sorted(tenures, key=lambda x: (-x.cumulative_days, x.person_id)):
        p = t.person
        assignment = assignments_by_pid.get(p.person_id)
        emp_no = p.employee_no or ""
        p_name = p.name or ""
        emp_status = p.employment_status or ""
        if kw and not (kw in emp_no.lower() or kw in p_name.lower()):
            continue

        month_label, eligible_for_month = _evaluate_tenure_for_month(t, ref_month)
        if status and t.status != status:
            continue

        if t.status in {
            PayrollRetentionTenure.Status.CANCELLED_CONVERSION,
            PayrollRetentionTenure.Status.RESIGNED_RESET,
        }:
            cancelled_or_reset_count += 1
        elif eligible_for_month:
            active_for_month_count += 1
        elif t.qualified_month and ref_month == t.qualified_month:
            qualified_pending_count += 1
        else:
            accumulating_count += 1

        prof = profiles_by_person.get(t.person_id)
        items.append(
            {
                "tenure_id": t.pk,
                "person_id": t.person_id,
                "employee_no": emp_no,
                "person_name": p_name,
                "department_name": person_department_name(p, assignment),
                "position_name": person_position_name(p, assignment),
                "work_location_name": person_work_location_name(p, assignment),
                "employment_type": p.employment_type or "",
                "employment_status": emp_status,
                "employment_status_label": EMPLOYMENT_STATUS_LABELS.get(
                    emp_status, emp_status or "未标注"
                ),
                "tenure_seq": t.tenure_seq,
                "is_current": t.is_current,
                "status": t.status,
                "status_label": status_labels.get(t.status, t.status),
                "month_status_label": month_label,
                "payout_eligible_for_month": eligible_for_month,
                "opening_days": fmt_days(t.opening_days),
                "opening_cutoff_month": t.opening_cutoff_month.strftime("%Y-%m")
                if t.opening_cutoff_month
                else None,
                "cumulative_days": fmt_days(t.cumulative_days),
                "threshold_days": fmt_days(t.threshold_days_snapshot),
                "monthly_standard": fmt_money(t.monthly_standard_amount),
                "qualified_month": t.qualified_month.strftime("%Y-%m")
                if t.qualified_month
                else None,
                "effective_month": t.effective_month.strftime("%Y-%m")
                if t.effective_month
                else None,
                "synced_to_profile_at": t.synced_to_profile_at.isoformat()
                if t.synced_to_profile_at
                else None,
                "terminated_month": t.terminated_month.strftime("%Y-%m")
                if t.terminated_month
                else None,
                "termination_reason": t.termination_reason or "",
                "profile_retention_active": prof.retention_subsidy_active if prof else None,
                "profile_retention_effective_month": (
                    prof.retention_subsidy_effective_month.strftime("%Y-%m")
                    if prof and prof.retention_subsidy_effective_month
                    else None
                ),
            }
        )

    batches = list(PayrollRetentionOpeningImportBatch.objects.order_by("-created_at")[:20])
    attach_user_names(batches, id_field="actor_id", name_field="actor_name")

    return {
        "month": ref_month.strftime("%Y-%m"),
        "policy": _serialize_policy(policy),
        "sealed_attendance_available": sealed_available,
        "accumulating_count": accumulating_count,
        "qualified_pending_count": qualified_pending_count,
        "active_for_month_count": active_for_month_count,
        "cancelled_or_reset_count": cancelled_or_reset_count,
        "items": items,
        "opening_batches": [_serialize_opening_batch(b) for b in batches],
    }


def retention_person_detail(actor, *, person_id: int) -> dict:
    """单人稳岗补贴全任职段及按月累计出勤下钻明细。"""
    require_payroll_permission(actor, PERM_VIEW_SUBSIDY_LEDGERS)
    person = get_object_or_404(
        Person.objects.select_related("organization", "position", "work_location_ref"),
        person_id=person_id,
    )
    assignment = active_assignments_by_person([person.person_id]).get(person.person_id)
    prof = PayrollPersonProfile.objects.filter(person=person).first()
    tenures = list(
        PayrollRetentionTenure.objects.filter(person=person)
        .prefetch_related("monthly_logs")
        .order_by("-tenure_seq")
    )
    status_labels = dict(PayrollRetentionTenure.Status.choices)
    emp_status = person.employment_status or ""

    return {
        "person_id": person.person_id,
        "employee_no": person.employee_no or "",
        "person_name": person.name or "",
        "department_name": person_department_name(person, assignment),
        "position_name": person_position_name(person, assignment),
        "work_location_name": person_work_location_name(person, assignment),
        "employment_type": person.employment_type or "",
        "employment_status": emp_status,
        "employment_status_label": EMPLOYMENT_STATUS_LABELS.get(emp_status, emp_status or "未标注"),
        "profile_retention_active": prof.retention_subsidy_active if prof else None,
        "profile_retention_amount": fmt_money(prof.retention_subsidy_amount) if prof else None,
        "profile_retention_effective_month": (
            prof.retention_subsidy_effective_month.strftime("%Y-%m")
            if prof and prof.retention_subsidy_effective_month
            else None
        ),
        "profile_retention_cancelled_month": (
            prof.retention_subsidy_cancelled_month.strftime("%Y-%m")
            if prof and prof.retention_subsidy_cancelled_month
            else None
        ),
        "tenures": [
            {
                "tenure_id": t.pk,
                "tenure_seq": t.tenure_seq,
                "is_current": t.is_current,
                "status": t.status,
                "status_label": status_labels.get(t.status, t.status),
                "opening_days": fmt_days(t.opening_days),
                "opening_cutoff_month": t.opening_cutoff_month.strftime("%Y-%m")
                if t.opening_cutoff_month
                else None,
                "cumulative_days": fmt_days(t.cumulative_days),
                "threshold_days": fmt_days(t.threshold_days_snapshot),
                "monthly_standard": fmt_money(t.monthly_standard_amount),
                "qualified_month": t.qualified_month.strftime("%Y-%m")
                if t.qualified_month
                else None,
                "effective_month": t.effective_month.strftime("%Y-%m")
                if t.effective_month
                else None,
                "synced_to_profile_at": t.synced_to_profile_at.isoformat()
                if t.synced_to_profile_at
                else None,
                "terminated_month": t.terminated_month.strftime("%Y-%m")
                if t.terminated_month
                else None,
                "termination_reason": t.termination_reason or "",
                "logs": [
                    _serialize_monthly_log(lg)
                    for lg in sorted(
                        t.monthly_logs.all(), key=lambda x: (x.month, x.source_kind, x.pk)
                    )
                ],
            }
            for t in tenures
        ],
    }


def export_retention_qualified_csv(actor, *, month: str | None = None, reason: str = "") -> dict:
    """受控导出当月稳岗达标资格清单（写薪资敏感审计 + SHA256 指纹，不计算折算实发金额）。"""
    user = require_payroll_permission(actor, PERM_VIEW_SUBSIDY_LEDGERS)
    ref_month = parse_month_start(month)
    data = list_retention_tenures(user, month=ref_month.strftime("%Y-%m"))
    eligible_rows = [r for r in data["items"] if r["payout_eligible_for_month"]]

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "归属月",
            "员工编号",
            "姓名",
            "部门",
            "岗位",
            "工作地点",
            "在职状态",
            "任职段序号",
            "期初累计天数",
            "当前累计总出勤天数(含加班)",
            "达标门槛天数",
            "首次达标月",
            "入档生效月",
            "月稳岗标准(元)",
            "当月资格状态",
            "薪资档案同步状态",
        ]
    )
    for r in eligible_rows:
        writer.writerow(
            [
                ref_month.strftime("%Y-%m"),
                csv_safe_text(r["employee_no"]),
                csv_safe_text(r["person_name"]),
                csv_safe_text(r["department_name"]),
                csv_safe_text(r["position_name"]),
                csv_safe_text(r["work_location_name"]),
                r["employment_status_label"],
                r["tenure_seq"],
                r["opening_days"],
                r["cumulative_days"],
                r["threshold_days"],
                r["qualified_month"] or "",
                r["effective_month"] or "",
                r["monthly_standard"],
                r["month_status_label"],
                "已同步薪资档案" if r["synced_to_profile_at"] else "待建薪资档案后自动同步",
            ]
        )

    content_csv = "\ufeff" + buf.getvalue()
    sha = hashlib.sha256(content_csv.encode("utf-8")).hexdigest()
    filename = f"retention-subsidy-qualified-{ref_month:%Y-%m}.csv"
    log = record_payroll_sensitive_audit(
        actor=user,
        action="payroll_retention.qualified_exported",
        object_type="payroll_retention_export",
        object_id=ref_month.strftime("%Y-%m"),
        reason=(reason or "").strip() or f"导出 {ref_month:%Y-%m} 稳岗达标资格清单",
        export_sha256=sha,
        detail={
            "filename": filename,
            "month": ref_month.strftime("%Y-%m"),
            "row_count": len(eligible_rows),
        },
        public_action="payroll_retention.qualified_exported",
        public_object_type="payroll_retention_tenure",
        public_after={
            "month": ref_month.strftime("%Y-%m"),
            "row_count": len(eligible_rows),
            "export_sha256": sha,
        },
    )
    return {
        "filename": filename,
        "content_csv": content_csv,
        "row_count": len(eligible_rows),
        "export_sha256": sha,
        "audit_log_id": log.pk,
    }
