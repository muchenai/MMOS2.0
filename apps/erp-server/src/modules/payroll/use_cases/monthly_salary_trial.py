"""二期月薪只读试算。没有上游依据的列为 None，不能导出或晋级正式批次。"""

import calendar
import re
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal

from django.db.models import Exists, OuterRef, Q
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from modules.hr import services as hr
from modules.organization.services import payroll_calendar_dates

from ..models import (
    MonthlySalaryAdjustment,
    PayrollAttendanceCycle,
    PayrollAttendanceFusionRow,
    PayrollEntity,
    PayrollRateApproval,
)
from ..schemas_monthly_trial import MonthlySalaryTrialRow
from . import rate_evidence as rates
from .attendance_fusion import (
    leave_coverage_for_month,
    observed_import_annual,
    sealed_leave_coverage,
    sealed_pay_inputs,
)
from .close_entity_weights import (
    TAX_TYPES,
    configured_tax_split,
    resolve_latest_profile_entity,
    unique_entity_ids_by_name,
)
from .monthly_adjustments import adjustment_snapshot, draft_month
from .monthly_salary_formulas import prorated_allowance
from .monthly_salary_inputs import confirmed_source_inputs, finish_trial_columns
from .monthly_source_releases import published_people, source_read_scope
from .payroll_access import PERM_MONTHLY_SALARY_TRIAL, require_payroll_permission
from .salary_employment import (
    PaySpan,
    employment_spans,
    period_base_columns,
    retention_at_month,
    retention_standard_amount,
    salary_segments,
    statutory_for_spans,
)

ZERO = Decimal(0)
COLUMNS = (
    *"ABCDEFGHIJKLMNOPQRSTUVWXYZ",
    *(f"A{c}" for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"),
    *(f"B{c}" for c in "ABCDEF"),
)
PENDING = (
    "未确认的补贴和税费显示为待补充，不按 0 元计算。核对草稿不会归档。",
    "名单来自已确认锁定的考勤、本月薪资档案、已确认的数据和手工记录。资料不全时，发薪名单仍可能变化。",
)


def humanize_salary_issue(message: str) -> str:
    """将底层算薪公式提示转换为可读的中文业务说明，不暴露枚举或内部字段名。"""
    text = str(message)
    replacements = (
        (
            "FULL_TIME 须有生效的月薪底薪；请核实末段 p_unit 与人员类型",
            "全职员工须配置生效中的月薪底薪，请核实薪资档案中的底薪单位与用工类型。",
        ),
        (
            "INTERN 的底薪应为日薪；请核实各段 p_unit 与人员类型",
            "实习生底薪须按日薪配置，请核实薪资档案中的底薪单位与用工类型。",
        ),
        (
            "kind 必须是 FULL_TIME、INTERN 或 PART_TIME",
            "员工用工类型待核对（仅支持全职、实习或兼职）。",
        ),
    )
    for raw, friendly in replacements:
        text = text.replace(raw, friendly)
    token_replacements = (
        (r"\bFULL_TIME\b", "全职员工"),
        (r"\bINTERN\b", "实习生"),
        (r"\bPART_TIME\b", "兼职员工"),
        (r"\bp_unit\b", "底薪单位"),
        (r"\ba_unit\b", "能力补贴单位"),
        (r"\bm_unit\b", "管理津贴单位"),
        (r"\bMONTHLY\b", "月薪"),
        (r"\bDAILY\b", "日薪"),
    )
    for pattern, friendly in token_replacements:
        text = re.sub(pattern, friendly, text)
    text = text.replace("已封口", "已锁定").replace("未封口", "未锁定").replace("封口", "考勤锁定")
    return text


def _text(value):
    if isinstance(value, Decimal):
        return format(value, "f")
    return str(value) if value is not None else None


def _annual(row, start, end, coverage=None):
    evidence = row.feishu_details_json or {}
    if row.functional_source == PayrollAttendanceFusionRow.FunctionalSource.RESIGNED_EXCEL_IMPORT:
        return observed_import_annual(row.leave_annual_days, evidence)
    if isinstance(evidence, dict) and "leave_coverage" in evidence and not coverage:
        coverage = sealed_leave_coverage(row, start, {})
        if not coverage:
            return None
    total = row.leave_annual_days
    if coverage:
        evidence = {**evidence, "annual_leave_observed": True}
        if "leaves" in coverage:
            evidence["leaves"] = coverage["leaves"]
            total = coverage["annual_total"]
    return feishu_annual_days(evidence, total, start, end)


def feishu_annual_days(evidence, total, start, end):
    if isinstance(evidence, dict) and evidence.get("annual_leave_observed") is False:
        return None
    leaves = evidence.get("leaves") if isinstance(evidence, dict) else None
    if not isinstance(leaves, list):
        return None
    confirmed = ZERO
    in_month = ZERO
    seen = set()
    for item in leaves:
        if not isinstance(item, dict):
            return None
        if item.get("category") != "annual":
            continue
        try:
            first, last = (
                date.fromisoformat(item["start_date"]),
                date.fromisoformat(item["end_date"]),
            )
            if not isinstance(item["days"], (str, int, Decimal)) or isinstance(item["days"], bool):
                return None
            days = Decimal(item["days"])
            if not days.is_finite() or days < 0 or first > last or days > (last - first).days + 1:
                return None
            instance = item.get("instance_code")
            if instance and instance in seen:
                return None
            if instance:
                seen.add(instance)
            confirmed += days
            if start <= first <= last <= end:
                in_month += days
            else:
                raw = item.get("paid_workdates")
                if (
                    not isinstance(raw, list)
                    or len(raw) > 366
                    or not instance
                    or not re.fullmatch(r"[0-9a-f]{64}", str(item.get("work_calendar_digest", "")))
                ):
                    return None
                dates = {date.fromisoformat(value) for value in raw}
                if (
                    len(dates) != days
                    or len(dates) != len(raw)
                    or any(not first <= day <= last for day in dates)
                ):
                    return None
                in_month += sum(start <= day <= end for day in dates)
        except (KeyError, TypeError, ValueError, ArithmeticError):
            return None
    # 没有年假记录时，旧版快照未区分「零天」和「来源未接通」，不可据此发薪。
    if confirmed == total and (confirmed > 0 or evidence.get("annual_leave_observed") is True):
        return in_month
    return None


def _retention(profile, used, kind, month, employed_at_end, values, issues, standard):
    """只消费入档资格和工资期任职；月标准额取当月稳岗政策，不写死 500。"""
    if any(v.change_type == "INTERN_RETENTION" and v.effective_from >= month for v in used):
        return ZERO
    eligible = retention_at_month(profile, month, kind, employed_at_end)
    if eligible is False:
        return ZERO
    if eligible is None or values["O"] is None:
        return None
    if profile.retention_subsidy_amount != standard:
        issues.append("稳岗档案标准与月薪折算规则不一致，须核对。")
        return None
    return prorated_allowance(
        eligible=True, required_days=values["L"], paid_days=values["O"], monthly_amount=standard
    )


@sensitive_variables()
def _trial_row(
    person,
    row,
    versions,
    cycle,
    start,
    end,
    workdays,
    paid_dates,
    ordinal,
    *,
    assignments,
    leave_coverage,
    record,
    source_facts,
    adjustment,
    exit_date,
    fund_refs,
    contract_company=None,
    person_meta=None,
    entity_id_by_name=None,
    tax_split=False,
    db_rate_version=0,
    retention_standard=None,
):
    if retention_standard is None:
        retention_standard = retention_standard_amount(start)
    values = dict.fromkeys(COLUMNS)
    extra = {}
    entity_id = None
    issues = []
    rate_segments = []
    statutory = len(paid_dates) if paid_dates is not None else None
    employee_no = (row.employee_no if row else person.employee_no) or ""
    name = row.person_name if row else person.name
    meta = person_meta or {}
    values.update(
        B=ordinal,
        C=employee_no,
        D=meta.get("recruitment_number"),
        E=name,
        G=person.employment_type,
        H=person.organization.organization_name if person.organization else None,
        I=person.position.position_name if person.position else None,
        K=meta.get("contract_start"),
    )
    if not employee_no:
        issues.append("缺少员工编号，不能以姓名代替。")
    if row is not None:
        facts = sealed_pay_inputs(row, cycle.sealed_at)
        required, attendance = facts["required_work_days"], facts["total_attendance_days"]
        values.update(
            L=required,
            M=attendance,
            AF=facts["project_performance_amount"],
            AG=facts["project_extra_amount"],
        )
        if workdays is None or len(workdays) != required:
            workdays, statutory, paid_dates = None, None, None
        values["N"] = statutory
        if statutory is None:
            issues.append("企业日历尚不能确认本月国家法定计薪日数（不按连休天数推算）。")
        proof = sealed_leave_coverage(row, start, leave_coverage, cycle_version=cycle.version)
        values["Q"] = _annual(row, start, end, proof)
        if proof and values["Q"] is not None:
            extra["leave_coverage_ref"] = (
                f"{proof['source_ref']}@{proof['version']}:{proof['digest']}"
            )
        if required > 0 and attendance >= 0:
            values["P"] = max(attendance - required, ZERO)
        else:
            issues.append("请核对已锁定的应出勤和实际出勤天数。")
    supp_leaves = proof.get("leaves") if row is not None and proof and "leaves" in proof else None
    supp_digest = proof["digest"] if supp_leaves is not None else None
    try:
        approval = rates.checked_record(
            record,
            cycle,
            person,
            versions,
            row,
            workdays,
            statutory,
            assignments=assignments,
            paid_dates=paid_dates,
            exit_date=exit_date,
            leave_supplement_digest=supp_digest,
        )
        special = approval and approval["mode"] in rates.SPECIAL
        # 已有离职事实与本期有额补扣足以办理特殊行。此时工资主体仍须核对。
        if special and exit_date and exit_date <= end:
            spans = [PaySpan(start, end, None)]
        else:
            spans = employment_spans(assignments, start, end, person, exit_date)
            if not spans:
                raise ValueError("工资期内没有在职区间，实际补发或扣费须按经核特殊行办理。")
        kind = spans[0].kind if len(spans) == 1 else "MIXED"
        eligible_statutory = statutory_for_spans(spans, paid_dates)
        if (
            row is not None
            and not special
            and values["P"] is not None
            and (attendance >= required or eligible_statutory is not None)
        ):
            values["O"] = min(required, attendance + (eligible_statutory or 0))
        segments, used = salary_segments(versions, spans, workdays, paid_dates=paid_dates)
        after = used[-1]
        entity_id, entity_name = resolve_latest_profile_entity(
            after, contract_company, entity_id_by_name or {}
        )
        if entity_id is None:
            issues.append("最新主合同未匹配到唯一启用的发薪主体，请核对。")
        types = {v.tax_type for v in used}
        tax = None if (len(types) > 1 and tax_split) else TAX_TYPES.get(after.tax_type)
        values.update(
            F=entity_name or None,
            J=tax,
            U=after.p_amount,
            V=after.a_amount,
            W=after.m_amount,
            X=segments[0]["p_amount"],
            Y=segments[0]["a_amount"],
            Z=segments[0]["m_amount"],
        )
        if len({v.pk for v in used}) > 1:
            values.update(
                R=after.get_change_type_display(),
                S=after.effective_from,
                # T 是文档的日历切点；有缺勤时具体计薪权重来自另行绑定的实绩。
                T=sum(day < after.effective_from for day in workdays) if len(used) == 2 else None,
            )
        values["AN"] = _retention(
            after.profile,
            used,
            kind,
            start,
            spans[-1].last == end,
            values,
            issues,
            retention_standard,
        )
        if values["J"] is None:
            issues.append("请确认劳务报税类型是连续劳务还是非连续劳务。")
        if special:
            rates.check_exception(
                approval,
                kind=kind,
                person=person,
                row=row,
                end=end,
                exit_date=exit_date,
                facts=source_facts,
                adjustment=adjustment,
                fund_refs=fund_refs,
                annual=values["Q"],
            )
            # 无行不是「封口出勤 0」：M 保留空白。仅对经核明确不适用的工资项给零。
            values.update(
                A="仅补发" if approval["mode"] == "ARREARS_ONLY" else "仅扣费",
                L=Decimal(len(workdays)),
                N=statutory,
                O=ZERO,
                P=ZERO,
                Q=ZERO,
            )
            values.update(dict.fromkeys(("AA", "AB", "AC", "AD", "AE", "AF", "AG"), ZERO))
            if adjustment is None:  # 核准的仅扣费行明确无手工应发；AM 仍为空。
                values.update(dict.fromkeys(("AQ", "AR", "AS", "AT"), ZERO))
            extra["exception_kind"] = approval["mode"]
        elif row and kind and values["P"] is not None and values["O"] is not None:
            amounts, days = period_base_columns(
                segments,
                used,
                required,
                attendance,
                eligible_statutory,
                values["Q"],
                approval=approval,
                row=row,
                working=workdays,
                issues=issues,
                supplement_leaves=supp_leaves,
            )
            values.update(amounts)
            if days is not None:
                extra["approved_rate_days"] = days
        if approval and values["AA"] is not None:
            extra["rate_approval"] = rates.approval_ref(approval)
    except ValueError as exc:
        # 只传预定义业务原因，不返回输入值或原始个人数据。
        issues.append(humanize_salary_issue(str(exc)))
    if row is not None and values["Q"] is None:
        issues.append("带薪年假来源未确认，或跨月审批尚未分摊。")
    if row is None and "exception_kind" not in extra:
        issues.append("本月缺少该员工的考勤记录，未按零出勤计薪。")
    if versions and workdays is not None:
        try:
            preview_spans = employment_spans(assignments, start, end, person, exit_date)
            if preview_spans:
                preview_segments, preview_used = salary_segments(
                    versions, preview_spans, workdays, paid_dates=paid_dates
                )
                if len(preview_segments) > 1:
                    repeats = Counter(v.pk for v in preview_used)
                    rate_segments = [
                        {
                            "segment_key": (
                                str(v.pk)
                                if repeats[v.pk] == 1
                                else f"{v.pk}@{s['starts_on'].isoformat()}"
                            ),
                            "version_id": v.pk,
                            "version_no": v.version_no,
                            "kind": s["kind"],
                            "starts_on": s["starts_on"].isoformat(),
                            "ends_on": s["ends_on"].isoformat(),
                            "working_capacity": _text(s["working_capacity"]),
                            "paid_capacity": _text(s.get("paid_capacity", s["working_capacity"])),
                        }
                        for v, s in zip(preview_used, preview_segments, strict=True)
                    ]
        except ValueError:
            rate_segments = []
    return {
        **extra,
        "person_id": person.pk,
        "employee_no": employee_no,
        "name": name,
        "salary_line": row.salary_line if row else "",
        "entity_id": entity_id,
        "profile_versions": [v.version_no for v in versions],
        "rate_approval_version": db_rate_version,
        "rate_segments": rate_segments,
        "columns": values,  # AU 与例外代扣结清后才投影为文本，保留折算分项的精确分数。
        "issues": issues,
    }


def _month_queries(start):
    end = start.replace(day=calendar.monthrange(start.year, start.month)[1])
    cycle = PayrollAttendanceCycle.objects.filter(
        month=start, status="SEALED", sealed_at__isnull=False
    ).first()
    versions = rates.month_versions(start, end)
    if cycle is None:
        return None, versions, rates.trial_people().none(), end
    published_ids, _ = published_people(start)
    adjustments = Exists(
        MonthlySalaryAdjustment.objects.filter(draft__cycle=cycle, person_id=OuterRef("pk"))
    )
    explicit = Q(pk__in=published_ids) | rates.confirmed_fee_people(start) | adjustments
    rows = cycle.fusion_rows.filter(person_id=OuterRef("pk"))
    people = rates.trial_people().filter(
        explicit | Exists(rows) | Exists(versions.filter(profile__person_id=OuterRef("pk")))
    )
    exits = hr.payroll_confirmed_exits(
        people.filter(employment_status="LEFT").values_list("pk", flat=True)
    )
    prior_exits = [pid for pid, last_day in exits.items() if last_day < start]
    if prior_exits:
        actual = rows.exclude(
            total_attendance_days=0,
            project_performance_amount=0,
            project_extra_amount=0,
            leave_annual_days=0,
        )
        people = people.filter(~Q(pk__in=prior_exits) | explicit | Exists(actual))
    return cycle, versions, people, end


@sensitive_variables()
def _build_trial_rows(cycle, versions, page, start, end, *, offset=0, with_deductions=True):
    if not page:
        return []
    ids = [p.pk for p in page]
    if any(not {"organization", "position"} <= p._state.fields_cache.keys() for p in page):
        # 税单等内部调用可传不同投影；按页补齐主库字段，不逐人懒加载 H/I。
        current = rates.trial_people().in_bulk(ids)
        page = [current[pid] for pid in ids]
    records = rates.rate_entries(cycle)
    exits, fund_refs = rates.exception_facts(cycle, ids, records)
    sealed = {r.person_id: r for r in cycle.fusion_rows.filter(person_id__in=ids)}
    by_person = defaultdict(list)
    for v in (
        versions.filter(profile__person_id__in=ids)
        .select_related("profile")
        .order_by("effective_from", "sort_order", "pk")
    ):
        by_person[v.profile.person_id].append(v)
    working, paid_dates = payroll_calendar_dates(start, end)
    assignments = hr.payroll_period_assignments(ids, start, end)
    contracts = hr.payroll_latest_contract_companies(
        ids, start=start, end=end, include_conflicts=True
    )
    trial_meta = hr.payroll_trial_person_meta(ids, as_of=end)
    db_rate_versions = dict(
        PayrollRateApproval.objects.filter(cycle=cycle, person_id__in=ids).values_list(
            "person_id", "version"
        )
    )
    entity_names = dict(
        PayrollEntity.objects.filter(is_enabled=True).order_by("pk").values_list("pk", "name")
    )
    entity_id_by_name = unique_entity_ids_by_name(entity_names)
    month_key = start.strftime("%Y-%m")
    tax_split = bool(configured_tax_split(month_key))
    leave_coverage = leave_coverage_for_month(start)
    retention_standard = retention_standard_amount(start)
    adjustments = {
        r.person_id: adjustment_snapshot(r)
        for r in MonthlySalaryAdjustment.objects.filter(draft__cycle=cycle, person_id__in=ids)
        .select_related("draft__cycle")
        .order_by("person_id", "-version")
        .distinct("person_id")
    }
    facts = confirmed_source_inputs(start, ids)
    deductions = {}
    if with_deductions:
        from .statutory_batches_read import confirmed_deduction_context

        deductions = confirmed_deduction_context(start, ids)
    from .close_exceptions import apply_exceptions, exceptions_context

    exceptions = exceptions_context(cycle, ids) if with_deductions else None
    items = []
    for idx, person in enumerate(page, offset + 1):
        pid = person.pk
        item = _trial_row(
            person,
            sealed.get(pid),
            by_person[pid],
            cycle,
            start,
            end,
            working,
            paid_dates,
            idx,
            assignments=assignments.get(pid, ()),
            leave_coverage=leave_coverage,
            record=records.get(str(pid), rates.NO_APPROVAL),
            source_facts=facts[pid],
            adjustment=adjustments.get(pid),
            exit_date=exits.get(pid),
            fund_refs=fund_refs.get(pid, ()),
            contract_company=contracts.get(pid),
            person_meta=trial_meta.get(pid),
            entity_id_by_name=entity_id_by_name,
            tax_split=tax_split,
            db_rate_version=db_rate_versions.get(pid, 0),
            retention_standard=retention_standard,
        )
        if "leave_coverage_ref" in item:
            facts[pid].references["leave_coverage"] = item["leave_coverage_ref"]
        if "rate_approval" in item:
            facts[pid].references["rate_approval"] = item["rate_approval"]
        if "performance" in facts[pid].basis_digests:
            item["performance_basis_ref"] = facts[pid].basis_digests["performance"]
        adjustment = adjustments.get(pid)
        proof = deductions.get(pid, {})
        refs = {
            **facts[pid].references,
            **proof.get("refs", {}),
            "attendance": f"{cycle.pk}@{cycle.version}",
        }
        item["issues"].extend(facts[pid].issues)
        if adjustment:
            refs["adjustment"] = f"{adjustment['id']}@{adjustment['version']}"
        item.update(
            adjustment_version=adjustment["version"] if adjustment else 0,
            adjustment=adjustment,
            source_refs=refs,
            missing_columns=finish_trial_columns(
                item["columns"],
                facts[pid],
                adjustment,
                proof.get("values", {}),
                item["issues"],
                eligible_period=start >= date(2026, 12, 1),
                labor_wages=proof.get("labor_wages", ()),
                split_tax=proof.get("split_tax"),
                retention_standard=retention_standard,
            ),
        )
        if with_deductions and proof.get("filing_income_by_part"):
            item["filing_income_by_part"] = proof["filing_income_by_part"]
        if proof.get("whole_tax"):
            actual = proof["whole_tax"]
            item["actual_tax_by_part"] = actual["by_part"]
            if actual["issue"]:
                item["issues"].append(actual["issue"])
        if proof.get("split_tax"):
            item["actual_tax_by_entity"] = proof["split_tax"]["by_entity"]
            if proof["split_tax"].get("by_part"):
                item["actual_tax_by_part"] = proof["split_tax"]["by_part"]
            if proof["split_tax"].get("fee_month"):
                item["source_refs"]["tax_fee_month"] = proof["split_tax"]["fee_month"]
        if exceptions is not None:
            apply_exceptions(item, proof, exceptions)
        item["issues"] = [humanize_salary_issue(msg) for msg in item["issues"]]
        item["columns"] = {k: _text(v) for k, v in item["columns"].items()}
        items.append(item)
    return items


@sensitive_variables()
@source_read_scope()
def taxable_wages_for_people(month, person_ids):
    """受信任的导入服务内部调用；绝不从上传内容读取本期 AU，也不反读本批代扣。"""
    start = draft_month(month)
    ids = set(person_ids)
    if not ids:
        return {}
    cycle, versions, people, end = _month_queries(start)
    values = dict.fromkeys(ids)
    if cycle is not None:
        people = people.filter(pk__in=ids).order_by("pk")
        for batch_start in range(0, len(ids), 500):
            page = list(people[batch_start : batch_start + 500])
            if not page:
                break
            for item in _build_trial_rows(cycle, versions, page, start, end, with_deductions=False):
                au = item["columns"]["AU"]
                values[item["person_id"]] = Decimal(au) if au is not None else None
    return values


@sensitive_variables()
@source_read_scope()
def monthly_salary_trial(actor, *, month, employee_no="", offset=0, limit=20):
    require_payroll_permission(actor, PERM_MONTHLY_SALARY_TRIAL)
    start = draft_month(month)
    if (
        type(offset) is not int
        or type(limit) is not int
        or offset < 0
        or not 1 <= limit <= 100
        or not isinstance(employee_no, str)
        or len(employee_no) > 64
    ):
        raise HttpError(422, "分页或员工编号参数无效")
    cycle, versions, people, end = _month_queries(start)
    result = {
        "month": start.strftime("%Y-%m"),
        "state": "NOT_SEALED",
        "sealed_at": None,
        "cycle_version": None,
        "total": 0,
        "items": [],
        "missing_sources": list(PENDING),
        "can_lock": False,
    }
    if cycle is None:
        return result
    # 状态描述整个已封口工资月，而不是当前筛选页或仅考勤底表的行数。
    month_state = "PREVIEW" if people.exists() else "EMPTY"
    if employee_no.strip():
        people = people.filter(
            Q(employee_no=employee_no.strip())
            | Exists(
                cycle.fusion_rows.filter(person_id=OuterRef("pk"), employee_no=employee_no.strip())
            )
        )
    page = list(people.order_by("employee_no", "pk")[offset : offset + limit])
    result.update(
        state=month_state,
        sealed_at=cycle.sealed_at,
        cycle_version=cycle.version,
        total=people.count(),
        # CLI 不经过 Ninja 响应序列化；两个入口都只返回公开 DTO。
        items=[
            MonthlySalaryTrialRow.model_validate(item).model_dump()
            for item in _build_trial_rows(cycle, versions, page, start, end, offset=offset)
        ],
    )
    return result
