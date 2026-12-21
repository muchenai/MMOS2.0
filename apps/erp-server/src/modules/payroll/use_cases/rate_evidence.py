"""§4 的受控例外：只读服务端核准件和封口事实，客户端不能签发分段、标准或零工资。"""

import calendar
import re
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal

from django.conf import settings
from django.db.models import Exists, F, OuterRef, Q
from django.views.decorators.debug import sensitive_variables

from modules.hr import services as hr
from modules.hr.models import Person
from modules.organization.services import payroll_calendar_dates

from ..models import (
    CoverageFundContribution,
    PayrollProfileVersion,
    PayrollRateApproval,
    PayrollStatutoryPosting,
    PayrollTaxSegmentPosting,
)
from .close_crypto import fingerprint

NO_APPROVAL = object()
SPECIAL = ("ARREARS_ONLY", "FEES_ONLY")
_HEADER = {"mode", "source_ref", "version", "basis_digest"}
_REGULAR = {
    "paid_days",
    "overtime_days",
    "monthly_equivalents",
    "annual_policy",
    "annual_dates",
    "part_time_default_zero",
}


def trial_people():
    return Person.objects.select_related("organization", "position").only(
        "person_id",
        "employee_no",
        "name",
        "employment_type",
        "employment_status",
        "hire_date",
        "organization__organization_name",
        "position__position_name",
    )


def month_versions(month, end):
    return PayrollProfileVersion.objects.filter(
        effective_from__lte=end, status__in=("EFFECTIVE", "CONFLICT_PENDING")
    ).filter(Q(effective_to__isnull=True) | Q(effective_to__gte=month))


def _postings(model, month):
    return model.objects.filter(
        salary_month=month,
        batch__salary_month=month,
        batch__fee_month=F("fee_month"),
        batch__status="CONFIRMED",
    )


def _backpay(month):
    return CoverageFundContribution.objects.filter(
        salary_month=month,
        contribution_type="BACKPAY",
        row__file__claimed=True,
        row__file__batch__status="CONFIRMED",
        row__file__batch__salary_month=month,
        row__file__batch__fee_month=F("fee_month"),
        row__file__batch__entity_id=F("entity_id"),
        row__person_id=F("person_id"),
        receipt__outcome="SUCCESS",
        receipt__archive_state="READY",
        receipt__task__status="SUCCESS",
        receipt__task__action="BACKPAY",
        receipt__task__fee_month=F("fee_month"),
        receipt__task__profile__kind="FUND",
        receipt__task__profile__person_id=F("person_id"),
        receipt__task__profile__entity_id=F("entity_id"),
    ).exclude(receipt__storage_path="")


def confirmed_fee_people(month):
    """只把已确认的真实费用行纳入核对；有费用并不等于获准跳过正常考勤。"""
    return (
        Exists(_postings(PayrollStatutoryPosting, month).filter(person_id=OuterRef("pk")))
        | Exists(
            _postings(PayrollTaxSegmentPosting, month).filter(
                person_id=OuterRef("pk"),
                entity_id=F("batch__entity_id"),
            )
        )
        | Exists(_backpay(month).filter(person_id=OuterRef("pk")))
    )


def rate_entries(cycle):
    entries = {}
    if getattr(cycle, "pk", None):
        for row in PayrollRateApproval.objects.filter(cycle_id=cycle.pk):
            payload = row.payload if isinstance(row.payload, dict) else {}
            entries[str(row.person_id)] = {
                **payload,
                "mode": row.mode,
                "source_ref": row.source_ref,
                "version": row.version,
                "basis_digest": row.basis_digest,
            }
    config = getattr(settings, "PAYROLL_CLOSE_CONFIG", {})
    periods = config.get("periods") if isinstance(config, dict) else None
    period = periods.get(cycle.month.strftime("%Y-%m")) if isinstance(periods, dict) else None
    static_entries = period.get("rate_approvals") if isinstance(period, dict) else None
    if isinstance(static_entries, dict):
        entries.update(static_entries)
    return entries


def _special_entry(raw):
    return isinstance(raw, dict) and raw.get("mode") in SPECIAL


@sensitive_variables()
def rate_basis_digest(
    cycle,
    person,
    versions,
    row,
    working,
    statutory,
    *,
    assignments=None,
    paid_dates=NO_APPROVAL,
    exit_date=NO_APPROVAL,
    leave_supplement_digest=None,
):
    """签发和消费绑定工资期生效事实，后一个月的主任职或主库展示字段变化不影响本月。"""
    month = cycle.month
    end = month.replace(day=calendar.monthrange(month.year, month.month)[1])
    if assignments is None:
        assignments = hr.payroll_period_assignments([person.pk], month, end).get(person.pk, ())
    if paid_dates is NO_APPROVAL:
        _, paid_dates = payroll_calendar_dates(month, end)
    if exit_date is NO_APPROVAL:
        exit_date = hr.payroll_confirmed_exits([person.pk]).get(person.pk)
    seal = (
        None
        if row is None
        else [
            row.pk,
            row.person_id,
            row.employee_no,
            row.person_name,
            row.salary_line,
            str(row.required_work_days),
            str(row.total_attendance_days),
            str(row.leave_annual_days),
            str(row.project_performance_amount),
            str(row.project_extra_amount),
            row.functional_source,
            row.feishu_details_json,
            row.line_segments_json,
        ]
    )
    return fingerprint(
        [
            "monthly-rate-v2",
            person.pk,
            person.employee_no,
            [
                [
                    a["pk"],
                    str(max(month, a["effective_from"])),
                    str(min(end, a["effective_to"] or end)),
                    a["employment_type"],
                    *([str(a["registered_from"])] if a.get("registered_from") else []),
                ]
                for a in assignments
            ],
            str(exit_date) if exit_date and exit_date <= end else None,
            str(person.hire_date),
            str(cycle.month),
            cycle.pk,
            cycle.version,
            cycle.status,
            str(cycle.sealed_at),
            seal,
            sorted(d.isoformat() for d in working) if working is not None else None,
            statutory,
            sorted(d.isoformat() for d in paid_dates) if paid_dates is not None else None,
            [
                [
                    v.pk,
                    v.profile_id,
                    v.version_no,
                    v.status,
                    str(v.effective_from),
                    str(v.effective_to),
                    v.payroll_entity_id,
                    v.tax_type,
                    v.change_type,
                    v.salary_line,
                    v.is_probation,
                    str(v.probation_ratio),
                    str(v.p_amount),
                    v.p_unit,
                    str(v.a_amount),
                    v.a_unit,
                    str(v.m_amount),
                    v.m_unit,
                ]
                for v in versions
            ],
            *(
                [["leave_supplement", leave_supplement_digest]]
                if leave_supplement_digest is not None
                else []
            ),
        ]
    )


@sensitive_variables()
def checked_record(
    raw,
    cycle,
    person,
    versions,
    row,
    working,
    statutory,
    *,
    assignments,
    paid_dates,
    exit_date,
    leave_supplement_digest=None,
):
    if raw is NO_APPROVAL:
        return None
    if not (
        isinstance(raw, dict)
        and raw.get("mode") in ("REGULAR", *SPECIAL)
        and isinstance(raw.get("source_ref"), str)
        and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", raw["source_ref"])
        and type(raw.get("version")) is int
        and 0 < raw["version"] < 2**31
        and raw.keys() >= _HEADER
        and raw.keys()
        <= _HEADER | (_REGULAR if raw["mode"] == "REGULAR" else {"fact_ref", "exit_date"})
        and cycle.status == "SEALED"
        and cycle.sealed_at is not None
        and working
        and person.employee_no
        and (
            row is None
            or (
                row.cycle_id == cycle.pk
                and row.person_id == person.pk
                and row.employee_no == person.employee_no
                and row.person_name == person.name
                and row.required_work_days == len(working)
            )
        )
        and versions
        and raw["basis_digest"]
        == rate_basis_digest(
            cycle,
            person,
            versions,
            row,
            working,
            statutory,
            assignments=assignments,
            paid_dates=paid_dates,
            exit_date=exit_date,
            leave_supplement_digest=leave_supplement_digest,
        )
    ):
        raise ValueError("计薪核准件不完整，或人员、归属月、封口、企业日历、薪资档案已变化。")
    return raw


def approval_ref(record):
    return f"{record['source_ref']}@{record['version']}:{fingerprint(record)}"


def _exact(value, pattern, label):
    if type(value) not in (int, str) or not re.fullmatch(pattern, str(value)):
        raise ValueError(f"{label}必须使用有界非负十进制文本或整数。")
    return Decimal(value)


def _day_counts(
    raw, versions, segments, expected, label, *, cap=True, capacity_field="working_capacity"
):
    repeats = Counter(v.pk for v in versions)
    keys = [
        str(v.pk) if repeats[v.pk] == 1 else f"{v.pk}@{s['starts_on'].isoformat()}"
        for v, s in zip(versions, segments, strict=True)
    ]
    if not isinstance(raw, dict) or raw.keys() != set(keys):
        raise ValueError(f"{label}须逐一绑定全部生效段，含明确为零的段。")
    counts = []
    for key, segment in zip(keys, segments, strict=True):
        days = _exact(raw[key], r"(?:0|[1-9][0-9]?)(?:\.[0-9]{1,4})?", label)
        limit = segment.get(capacity_field)
        if limit is None:
            limit = segment["working_capacity"]
        if cap and days > limit:
            raise ValueError(f"{label}超过该段的可计薪日数上限。")
        counts.append(days)
    if expected is None or sum(counts) != expected:
        raise ValueError(f"{label}与封口的本月总天数不符。")
    return counts


def _annual_dates(raw, row, working, total, segments, *, supplement_leaves=None):
    if not isinstance(raw, dict) or len(raw) > 31:
        raise ValueError("发生段年假须列出本月每个实际计薪工作日及天数。")
    by_date = {}
    for key, value in raw.items():
        try:
            day = date.fromisoformat(key)
        except (TypeError, ValueError):
            raise ValueError("年假计薪日期无效。") from None
        days = _exact(value, r"(?:0|1)(?:\.[0-9]{1,4})?", "每日年假")
        if day.isoformat() != key or day not in working or not 0 < days <= 1:
            raise ValueError("发生段年假只能按本月企业工作日逐日确认，单日不得超过一天。")
        by_date[day] = days
    if total is None or sum(by_date.values()) != total:
        raise ValueError("核准年假日期之和与封口 Q 不符。")
    if row.functional_source != "RESIGNED_EXCEL_IMPORT" and by_date:
        # 调用前 _annual 已校验审批时长和跨月分日；核对新依据不能把已有审批挪到其他段。
        seen = set()
        source_leaves = (
            supplement_leaves
            if supplement_leaves is not None
            else row.feishu_details_json["leaves"]
        )
        for leave in source_leaves:
            if leave.get("category") != "annual":
                continue
            first, last = (
                date.fromisoformat(leave["start_date"]),
                date.fromisoformat(leave["end_date"]),
            )
            dates = {d for d in by_date if first <= d <= last}
            month = next(iter(working)).replace(day=1)
            if first.replace(day=1) != month or last.replace(day=1) != month:
                paid = {date.fromisoformat(d) for d in leave["paid_workdates"]} & working
                matches = paid == dates and all(by_date[d] == 1 for d in dates)
            else:
                matches = sum(by_date[d] for d in dates) == Decimal(leave["days"])
            if seen & dates or not matches:
                raise ValueError("核准年假日期与封口审批的实际日期或时长不符。")
            seen.update(dates)
        if seen != by_date.keys():
            raise ValueError("年假计薪日期未被封口审批覆盖。")
    assigned = set()
    for segment in segments:
        dates = {d for d in by_date if segment["starts_on"] <= d <= segment["ends_on"]}
        segment["annual_days"] = sum((by_date[d] for d in dates), Decimal(0))
        assigned.update(dates)
    if assigned != by_date.keys():
        raise ValueError("年假计薪日期不在本人的有效工资档案区间。")


@sensitive_variables()
def apply_rate_terms(
    approval,
    segments,
    versions,
    paid,
    annual,
    kind,
    *,
    row,
    working,
    supplement_leaves=None,
):
    """只在依据、合计和每段上界全部成立后返回实际天数；末段同样要明示。"""
    if not approval:
        return None, None, False
    days = None
    if "paid_days" in approval:
        counts = _day_counts(
            approval["paid_days"],
            versions,
            segments,
            paid,
            "已核计薪天数",
            capacity_field="paid_capacity",
        )
        days = defaultdict(Decimal)
        for i, (segment, ver, n) in enumerate(zip(segments, versions, counts, strict=True)):
            days[ver.pk] += n
            if i < len(segments) - 1:
                segment["days_before_next"] = n
    if "overtime_days" in approval:
        if kind != "MIXED":
            raise ValueError("逐段超应勤依据只用于月内用工类型变化。")
        overtime = max(row.total_attendance_days - row.required_work_days, Decimal(0))
        counts = _day_counts(
            approval["overtime_days"], versions, segments, overtime, "各段超应勤", cap=False
        )
        for segment, n in zip(segments, counts, strict=True):
            segment["overtime_days"] = n
    equivalents = approval.get("monthly_equivalents", {})
    if not isinstance(equivalents, dict) or not equivalents.keys() <= {str(v.pk) for v in versions}:
        raise ValueError("核准月标准引用了未生效或不属于本人的版本。")
    for segment, ver in zip(segments, versions, strict=True):
        if str(ver.pk) not in equivalents:
            continue
        items = equivalents[str(ver.pk)]
        if not isinstance(items, dict) or not items or not items.keys() <= {"p", "a", "m"}:
            raise ValueError("核准月标准须明确绑定日薪分项。")
        segment["monthly_equivalents"] = {
            k: _exact(v, r"(?:0|[1-9][0-9]{0,9})(?:\.[0-9]{1,2})?", "分项月标准")
            for k, v in items.items()
        }
    policy = approval.get("annual_policy")
    if policy not in (None, "PRE_CHANGE", "LEAVE_SEGMENTS") or ("annual_dates" in approval) != (
        policy == "LEAVE_SEGMENTS"
    ):
        raise ValueError("年假核准件的规则与逐日依据不一致。")
    if policy == "LEAVE_SEGMENTS":
        _annual_dates(
            approval["annual_dates"],
            row,
            working,
            annual,
            segments,
            supplement_leaves=supplement_leaves,
        )
    default_zero = approval.get("part_time_default_zero", False)
    if type(default_zero) is not bool or (
        default_zero and not any(s["kind"] == "PART_TIME" for s in segments)
    ):
        raise ValueError("只有核准的兼职协议可确认默认零计费项。")
    return days, policy, default_zero


@sensitive_variables()
def exception_facts(cycle, person_ids, entries):
    exits = hr.payroll_confirmed_exits(person_ids)
    ids = [pid for pid in person_ids if _special_entry(entries.get(str(pid)))]
    if not ids:
        return exits, {}
    # 不读 AV 或待导入税单，不能用本次个税声明证明本次 AU 应为零。
    funds = defaultdict(set)
    for pid, pk, batch, version in (
        _postings(PayrollStatutoryPosting, cycle.month)
        .filter(
            kind="FUND",
            personal__gt=0,
            person_id__in=ids,
        )
        .values_list("person_id", "pk", "batch_id", "batch__version")
    ):
        funds[pid].add(f"fund:{pk}:{batch}@{version}")
    for pid, pk, receipt in (
        _backpay(cycle.month)
        .filter(person_id__in=ids, personal__gt=0)
        .values_list("person_id", "pk", "receipt_id")
    ):
        funds[pid].add(f"fund-backpay:{pk}:receipt:{receipt}")
    return exits, funds


@sensitive_variables()
def check_exception(
    approval, *, kind, person, row, end, exit_date, facts, adjustment, fund_refs, annual
):
    mode = approval["mode"]
    if (exit_date is not None and exit_date <= end) or kind != "PART_TIME":
        if (
            exit_date is None
            or exit_date > end
            or approval.get("exit_date") != exit_date.isoformat()
        ):
            raise ValueError("特殊行缺少本人已生效且日期一致的离职事实。")
    elif "exit_date" in approval or (
        person.employment_status not in ("EMPLOYED", "LEAVING")
        and not (exit_date and exit_date > end)
    ):
        raise ValueError("特殊行须有有效的兼职协议或已生效的离职事实。")
    ended_before = exit_date is not None and exit_date < end.replace(day=1)
    if row is not None and (
        row.total_attendance_days != 0
        or row.project_performance_amount != 0
        or row.project_extra_amount != 0
        or (annual != 0 and not (annual is None and ended_before))
        or row.leave_annual_days != 0
    ):
        raise ValueError("仅补发／仅扣费与封口出勤、项目收入或年假不一致。")
    if any(v for k, v in facts.values.items() if k not in ("AW", "AX", "AY")):
        raise ValueError("仅补发／仅扣费与本月已确认的其他收入或补贴资格不一致。")
    refs = set(fund_refs)
    amounts = adjustment["amounts"] if adjustment else {}
    manual = {k for k, v in amounts.items() if v is not None and Decimal(v) != 0}
    if mode == "ARREARS_ONLY":
        refs.clear()
        if manual and manual <= {"AR", "AS"}:
            refs.add(f"adjustment:{adjustment['id']}@{adjustment['version']}")
    else:
        if manual - {"AT"}:
            raise ValueError("仅扣费行与本月已核的手工收入不一致。")
        if "AT" in manual:
            refs.add(f"adjustment:{adjustment['id']}@{adjustment['version']}")
        if all(k in facts.values for k in ("AW", "AX", "AY")) and any(
            facts.values[k] > 0 for k in ("AW", "AX", "AY")
        ):
            fee_month = facts.references["social_fee_month"]
            manifests = settings.PAYROLL_MONTHLY_SOURCE_RELEASES.get(end.strftime("%Y-%m"), {})
            manifest = manifests.get("insurance") if isinstance(manifests, dict) else None
            digest = facts.basis_digests.get("insurance") or (
                manifest.get("sha256") if isinstance(manifest, dict) else None
            )
            if isinstance(digest, str) and digest:
                refs.add(f"insurance:{facts.references['insurance']}:{fee_month}:{digest}")
    if not isinstance(approval.get("fact_ref"), str) or approval["fact_ref"] not in refs:
        raise ValueError("特殊行未绑定本人的已核补发修订或实际非零费用行。")


@sensitive_variables()
def approved_exception_people(cycle):
    """供税单名册复核无考勤的特殊行。只读扣款前事实，不调用税单导入或反读 AV。"""
    if cycle.status != "SEALED" or cycle.sealed_at is None:
        return set()
    candidates = [
        int(k)
        for k, record in rate_entries(cycle).items()
        if _special_entry(record)
        and isinstance(k, str)
        and re.fullmatch(r"[1-9][0-9]{0,18}", k)
        and int(k) < 2**63
    ]
    if not candidates:
        return set()
    from .monthly_salary_trial import _build_trial_rows
    from .monthly_source_releases import source_read_scope

    month = cycle.month
    end = month.replace(day=calendar.monthrange(month.year, month.month)[1])
    versions = month_versions(month, end)
    approved = set()
    with source_read_scope():
        for off in range(0, len(candidates), 500):
            page = list(trial_people().filter(pk__in=candidates[off : off + 500]))
            for item in _build_trial_rows(cycle, versions, page, month, end, with_deductions=False):
                if item.get("exception_kind") in SPECIAL and item["columns"]["AU"] is not None:
                    approved.add(item["person_id"])
    return approved


def _rate_approval_snapshot(row: PayrollRateApproval) -> dict:
    return {
        "id": row.pk,
        "person_id": row.person_id,
        "month": row.cycle.month.strftime("%Y-%m"),
        "version": row.version,
        "mode": row.mode,
        "source_ref": row.source_ref,
        "basis_digest": row.basis_digest,
        "reason": row.reason,
    }


def rate_approval_receipt(actor, approval_id: int) -> dict:
    from django.shortcuts import get_object_or_404

    from .payroll_access import PERM_MANAGE_ADJUSTMENTS, require_payroll_permission

    require_payroll_permission(actor, PERM_MANAGE_ADJUSTMENTS)
    return _rate_approval_snapshot(
        get_object_or_404(PayrollRateApproval.objects.select_related("cycle"), pk=approval_id)
    )


@sensitive_variables()
def save_monthly_rate_approval(actor, person_id: int, **values) -> dict:
    import hashlib
    import json

    from django.db import transaction
    from ninja.errors import HttpError
    from pydantic import ValidationError

    from ..schemas_monthly_trial import RateApprovalIn
    from .attendance_fusion import (
        leave_coverage_for_month,
        sealed_leave_coverage,
        sealed_pay_inputs,
    )
    from .monthly_adjustments import (
        MonthlySalaryAdjustment,
        adjustment_members,
        adjustment_snapshot,
        draft_month,
        touch_draft,
        writable_draft,
    )
    from .monthly_salary_inputs import confirmed_source_inputs
    from .monthly_salary_trial import _annual
    from .monthly_source_releases import source_read_scope
    from .payroll_access import PERM_MANAGE_ADJUSTMENTS, require_payroll_permission
    from .payroll_audit import record_payroll_sensitive_audit
    from .salary_employment import (
        PaySpan,
        employment_spans,
        period_base_columns,
        salary_segments,
        statutory_for_spans,
    )

    user = require_payroll_permission(actor, PERM_MANAGE_ADJUSTMENTS)
    try:
        data = RateApprovalIn.model_validate(values)
    except ValidationError:
        raise HttpError(422, "分段计薪核定参数格式无效") from None
    reason = data.reason.strip()
    if not reason or "\x00" in reason or "\x00" in data.source_ref:
        raise HttpError(422, "请填写有效的核定事由与依据编号")
    payload_keys = (
        "paid_days",
        "overtime_days",
        "monthly_equivalents",
        "annual_policy",
        "annual_dates",
        "part_time_default_zero",
        "fact_ref",
        "exit_date",
    )
    payload = {key: getattr(data, key) for key in payload_keys if getattr(data, key) is not None}
    canonical = {
        "person_id": person_id,
        "month": data.month,
        "expected_version": data.expected_version,
        "mode": data.mode,
        "source_ref": data.source_ref,
        "reason": reason,
        "payload": payload,
    }
    req_digest = hashlib.sha256(
        json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()

    with transaction.atomic():
        previous = (
            PayrollRateApproval.objects.select_related("cycle")
            .filter(approved_by=user, idempotency_key=data.idempotency_key)
            .first()
        )
        if previous is not None:
            if previous.request_digest != req_digest:
                raise HttpError(409, "幂等键已用于不同分段计薪核定")
            return _rate_approval_snapshot(previous)

        month = draft_month(data.month)
        draft = writable_draft(month)
        if person_id not in adjustment_members(draft, (person_id,)):
            raise HttpError(404, "员工不在本月已核名单内")
        existing = (
            PayrollRateApproval.objects.select_for_update()
            .select_related("cycle")
            .filter(cycle=draft.cycle, person_id=person_id)
            .first()
        )
        current_version = existing.version if existing is not None else 0
        if current_version != data.expected_version:
            raise HttpError(409, "该员工分段计薪核定已更新，请刷新后重试")

        person = trial_people().filter(pk=person_id).first()
        if person is None:
            raise HttpError(404, "未找到该员工")
        end = month.replace(day=calendar.monthrange(month.year, month.month)[1])
        versions = list(
            month_versions(month, end)
            .filter(profile__person_id=person_id)
            .select_related("profile")
            .order_by("effective_from", "sort_order", "pk")
        )
        row = draft.cycle.fusion_rows.filter(person_id=person_id).first()
        working, paid_dates = payroll_calendar_dates(month, end)
        statutory = len(paid_dates) if paid_dates is not None else None
        if row is not None and (working is None or len(working) != row.required_work_days):
            raise HttpError(409, "企业日历工作日与封口应出勤天数不一致，请先确认企业日历")
        assignments = hr.payroll_period_assignments([person_id], month, end).get(person_id, ())
        exit_date = hr.payroll_confirmed_exits([person_id]).get(person_id)
        leave_cov = leave_coverage_for_month(month)
        proof = (
            sealed_leave_coverage(row, month, leave_cov, cycle_version=draft.cycle.version)
            if row is not None
            else None
        )
        supp_leaves = proof.get("leaves") if proof and "leaves" in proof else None
        supp_digest = proof["digest"] if supp_leaves is not None else None
        digest = rate_basis_digest(
            draft.cycle,
            person,
            versions,
            row,
            working,
            statutory,
            assignments=assignments,
            paid_dates=paid_dates,
            exit_date=exit_date,
            leave_supplement_digest=supp_digest,
        )
        next_version = current_version + 1
        raw = {
            **payload,
            "mode": data.mode,
            "source_ref": data.source_ref,
            "version": next_version,
            "basis_digest": digest,
        }
        try:
            checked_record(
                raw,
                draft.cycle,
                person,
                versions,
                row,
                working,
                statutory,
                assignments=assignments,
                paid_dates=paid_dates,
                exit_date=exit_date,
                leave_supplement_digest=supp_digest,
            )
            if data.mode in SPECIAL:
                spans = (
                    [PaySpan(month, end, None)]
                    if exit_date and exit_date <= end
                    else employment_spans(assignments, month, end, person, exit_date)
                )
                if not spans:
                    raise ValueError("工资期内没有在职区间，实际补发或扣费须按经核特殊行办理。")
                kind = spans[0].kind if len(spans) == 1 else "MIXED"
                annual = _annual(row, month, end, proof) if row is not None else None
                adj_row = (
                    MonthlySalaryAdjustment.objects.filter(
                        draft__cycle=draft.cycle, person_id=person_id
                    )
                    .select_related("draft__cycle")
                    .order_by("-version")
                    .first()
                )
                adj = adjustment_snapshot(adj_row) if adj_row is not None else None
                with source_read_scope():
                    facts = confirmed_source_inputs(month, [person_id])[person_id]
                _, fund_refs = exception_facts(draft.cycle, [person_id], {str(person_id): raw})
                check_exception(
                    raw,
                    kind=kind,
                    person=person,
                    row=row,
                    end=end,
                    exit_date=exit_date,
                    facts=facts,
                    adjustment=adj,
                    fund_refs=fund_refs.get(person_id, ()),
                    annual=annual,
                )
            else:
                if row is None:
                    raise ValueError("该员工缺少封口考勤行，不能按常规分段出勤核定。")
                spans = employment_spans(assignments, month, end, person, exit_date)
                if not spans:
                    raise ValueError("工资期内没有在职区间。")
                segments, used = salary_segments(versions, spans, working, paid_dates=paid_dates)
                facts_in = sealed_pay_inputs(row, draft.cycle.sealed_at)
                required = facts_in["required_work_days"]
                attendance = facts_in["total_attendance_days"]
                eligible_statutory = statutory_for_spans(spans, paid_dates)
                annual = _annual(row, month, end, proof)
                period_base_columns(
                    segments,
                    used,
                    required,
                    attendance,
                    eligible_statutory,
                    annual,
                    approval=raw,
                    row=row,
                    working=working,
                    issues=[],
                    supplement_leaves=supp_leaves,
                )
        except ValueError as exc:
            raise HttpError(422, str(exc)) from None

        if existing is None:
            saved = PayrollRateApproval.objects.create(
                cycle=draft.cycle,
                person_id=person_id,
                mode=data.mode,
                source_ref=data.source_ref,
                version=next_version,
                basis_digest=digest,
                payload=payload,
                reason=reason,
                idempotency_key=data.idempotency_key,
                request_digest=req_digest,
                approved_by=user,
            )
        else:
            existing.mode = data.mode
            existing.source_ref = data.source_ref
            existing.version = next_version
            existing.basis_digest = digest
            existing.payload = payload
            existing.reason = reason
            existing.idempotency_key = data.idempotency_key
            existing.request_digest = req_digest
            existing.approved_by = user
            existing.save(
                update_fields=[
                    "mode",
                    "source_ref",
                    "version",
                    "basis_digest",
                    "payload",
                    "reason",
                    "idempotency_key",
                    "request_digest",
                    "approved_by",
                    "updated_at",
                ]
            )
            saved = existing

        touch_draft(draft)
        record_payroll_sensitive_audit(
            actor=user,
            action="payroll.rate_approval.saved",
            object_type="payroll_rate_approval",
            object_id=saved.pk,
            person_id=person_id,
            detail={
                "version": saved.version,
                "previous_version": current_version,
                "mode": saved.mode,
                "source_ref": saved.source_ref,
            },
            public_action="payroll.rate_approval.saved",
            public_object_type="payroll_rate_approval",
            public_after={"cycle_id": draft.cycle_id, "version": saved.version},
        )
        return _rate_approval_snapshot(saved)
