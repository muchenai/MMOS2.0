"""薪酬内部只读投影：验收交付区间归成本，开票日期归周期，不取经营净收入或实发工资。"""

from datetime import datetime, time, timedelta
from decimal import Decimal
from fractions import Fraction
from zoneinfo import ZoneInfo

from django.db.models import F, OuterRef, Prefetch, Q, Subquery
from django.utils import timezone

from modules.integration.models import FinanceApprovalRecord

from ..models import (
    AcceptanceBatch,
    InvoiceAllocation,
    OperatingWeeklyReport,
    PartTimeApprovalCost,
    ProjectMember,
    ProjectOutputConfiguration,
    ProjectOutputFact,
    ProjectRoleAssignment,
    ProjectTrial,
    ProjectTrialResultRevision,
    SettlementInvoice,
)
from .operations.manager_periods import manager_segments
from .operations.periods import DateRange

ZONE = ZoneInfo("Asia/Shanghai")
ONE = Decimal(1)
TAX = Decimal("1.06")
QC_WORK = ("质检", "有产值质检", "内部质检", "检查")
COST_KEYS = ("part_time", "employee_theory", "overage", "subsidy", "performance", "other")


def _days(start, end):
    return (start + timedelta(days=n) for n in range((end - start).days + 1))


def _exact(pair):
    if not isinstance(pair, list) or len(pair) != 2:
        return None
    try:
        return Fraction(int(pair[0]), int(pair[1]))
    except (ValueError, TypeError, ZeroDivisionError):
        return None


def _weekly(report, start, end):
    data = report.result
    result = {"employee_theory": None, "subsidy": None, "other": None}
    if (
        report.calculation_status != "SUCCEEDED"
        or report.calculation_version != report.desired_version
        or not data.get("input_fingerprint")
    ):
        return result
    scope = set(day.isoformat() for day in _days(start, end))
    daily = {row["day"]: row for row in data.get("daily", []) if row["day"] in scope}
    # 月度标签、岗位映射等故障不能因某一天局部工时为零而被抹掉。
    if data.get("details", {}).get("internal_cost", {}).get("complete") and daily.keys() == scope:
        values = [_exact(row.get("internal_cost_exact")) for row in daily.values()]
        if all(value is not None for value in values):
            result["employee_theory"] = sum(values, Fraction())
    detail = {row["day"]: row["components"] for row in data.get("cost_detail", {}).get("daily", [])}
    for field, key in (("subsidy", "subsidy"), ("extra_cost", "other")):
        whole = getattr(report, field)
        try:
            amount = Fraction(whole)
        except (ValueError, TypeError, ZeroDivisionError):
            amount = None
        if amount is not None and amount >= 0 and (len(scope) == 7 or amount == 0):
            result[key] = amount
        elif scope <= detail.keys():
            parts = [detail[d].get(field, {}) for d in scope]
            values = [_exact(r.get("exact")) if r.get("complete") else None for r in parts]
            if all(v is not None for v in values):
                result[key] = sum(values, Fraction())
    return result


def _costs(project, start, end, *, overlap):
    costs = dict.fromkeys(COST_KEYS)
    refs, issues = [], []
    if not start or not end or end < start or overlap:
        # 重叠期间的整项目成本不能同时算入两个验收，需逐验收归属的核定底表。
        return costs, refs, issues
    first = start - timedelta(days=(start.weekday() - 4) % 7)
    reports = list(
        OperatingWeeklyReport.objects.filter(
            project=project, week_start__range=(first, end)
        ).order_by("week_start")
    )
    if len(reports) == (end - first).days // 7 + 1:
        pieces = []
        for report in reports:
            refs.append(
                f"weekly:{report.pk}:v{report.version}:calc{report.calculation_version}:"
                f"{report.result.get('input_fingerprint', '')}"
            )
            pieces.append(
                _weekly(
                    report,
                    max(start, report.week_start),
                    min(end, report.week_start + timedelta(days=6)),
                )
            )
        for key in ("employee_theory", "subsidy", "other"):
            values = [piece[key] for piece in pieces]
            if all(v is not None for v in values):
                total = sum(values, Fraction())
                costs[key] = Decimal(total.numerator) / Decimal(total.denominator)
    records = FinanceApprovalRecord.objects.filter(
        project=project, approval_type="PROJECT_PAYMENT", conclusion="APPROVED"
    )
    pending = records.exclude(
        parttimeapprovalcost__project=project,
        parttimeapprovalcostprocessing__state="SUCCEEDED",
        parttimeapprovalcostprocessing__generation=F("approved_generation"),
    )
    # 缺少落账日期/未完成代次不能默认为项目没有实际支付，也不能用理论外包成本代替。
    if (
        pending.exists()
        or PartTimeApprovalCost.objects.filter(record__in=records, cost_date__isnull=True).exists()
    ):
        issues.append("项目存在未归集或未定日期的兼职项目付款，请先核实")
    else:
        actual = list(
            PartTimeApprovalCost.objects.filter(
                project=project, record__in=records, cost_date__range=(start, end)
            ).order_by("pk")
        )
        if any(r.currency != "CNY" or r.amount < 0 for r in actual):
            issues.append("兼职付款币种或金额未核实")
        elif actual:
            costs["part_time"] = sum(r.amount for r in actual)
            refs.extend(f"part-time:{r.pk}:g{r.generation}:{r.source_digest}" for r in actual)
    # 超量提成、专项绩效现有月度汇总不区分交付批次；未建立明确归属前由核定成本发布件补齐。
    return costs, refs, issues


def _roles(project, start, end, pm, refs):
    roles = {r: {} for r in ("PM", "PA", "QA", "QC")}
    if pm:
        roles["PM"][pm] = 1
    elif start and end and start <= end:
        segments = manager_segments([project], DateRange(start, end))[project.pk]
        owners = {segment.manager_id for segment in segments}
        if len(owners) == 1 and None not in owners:
            roles["PM"][next(iter(owners))] = 1
        # 涉及改派不能把整段利润默认为最后一位 PM 所有，须有明确交接或财务拆分。
        refs.extend(
            f"project-pm:{project.pk}:{seg.start}/{seg.end}:{seg.manager_id}:v{project.version}"
            for seg in segments
        )
    if not start or not end or start > end:
        return roles, []
    begin = datetime.combine(start, time.min, ZONE)
    after = datetime.combine(end + timedelta(days=1), time.min, ZONE)
    for pk, role, pid in (
        ProjectRoleAssignment.objects.filter(project=project, created_at__lt=after)
        .order_by("pk")
        .values_list("pk", "role", "person_id")
    ):
        roles[role][pid] = 1
        refs.append(f"role:{pk}:{role}:{pid}")
    members = (
        ProjectMember.objects.filter(project=project, member_type="INTERNAL", joined_at__lt=after)
        .filter(Q(exited_at__isnull=True) | Q(exited_at__gte=begin))
        .order_by("pk")
    )
    for member in members:
        role = {
            "PA": "PA",
            "QA": "QA",
            "项目助理": "PA",
            "高级项目助理": "PA",
            "质控组长": "QA",
            "质检员": "QC",
        }.get(member.project_role)
        if role:
            roles[role][member.person_id] = 1
            refs.append(f"member:{member.pk}:{role}:{member.person_id}")
    config = ProjectOutputConfiguration.objects.filter(project=project).first()
    observations = []
    if config:
        facts = ProjectOutputFact.objects.filter(
            project=project,
            logical_source_id=config.logical_source_id,
            work_date__range=(start, end),
            record_kind="DETAIL",
            confirmation_status="已确认",
            last_job__project=project,
            last_job__logical_source_id=config.logical_source_id,
            last_job__status__in=("SUCCEEDED", "PARTIAL"),
            work_type__in=QC_WORK,
            person__isnull=False,
        ).order_by("pk")
        for fact in facts:
            roles["QC"][fact.person_id] = 1
            observations.append(
                (
                    fact.pk,
                    fact.person_id,
                    str(fact.work_date),
                    str(fact.effective_quantity) if fact.effective_quantity is not None else None,
                )
            )
    return roles, observations


def _facts(project, subject, start, end, pm, *, overlap):
    costs, refs, issues = _costs(project, start, end, overlap=overlap)
    roles, observations = _roles(project, start, end, pm, refs)
    return dict(
        project_id=project.pk,
        project_name=project.project_name,
        parent_id=project.parent_id or project.pk,
        parent_name=project.parent.project_name if project.parent_id else project.project_name,
        subject=subject,
        period_start=str(start) if start else None,
        period_end=str(end) if end else None,
        costs=costs,
        roles=roles,
        quality=observations,
        sources=refs,
        issues=issues,
    )


def profit_commission_sources(*, start, end_exclusive):
    """仅供已鉴权薪资服务消费。[上月20日，本月20日)；分摊的成本按验收区间而非开票月截取。"""
    inputs, issues, cached = [], [], {}
    allocations = InvoiceAllocation.objects.select_related(
        "batch__project__parent", "batch__billing_request"
    ).order_by("pk")
    invoices = (
        SettlementInvoice.objects.filter(
            status="ISSUED", issued_on__gte=start, issued_on__lt=end_exclusive
        )
        .prefetch_related(Prefetch("allocations", queryset=allocations))
        .order_by("pk")
    )
    for invoice in invoices:
        lines = list(invoice.allocations.all())
        if not lines or sum(line.amount for line in lines) != invoice.amount:
            issues.append(f"发票 #{invoice.pk} 缺少完整分摊行")
        for line in lines:
            b = line.batch
            if b.status != "ACCEPTED":
                issues.append(f"发票 #{invoice.pk} 的验收 #{b.pk} 未通过")
                continue
            if b.pk not in cached:
                billing = getattr(b, "billing_request", None)
                lo, hi = b.period_start, b.period_end
                overlap = bool(
                    lo
                    and hi
                    and AcceptanceBatch.objects.filter(
                        project=b.project,
                        status="ACCEPTED",
                        period_start__lte=hi,
                        period_end__gte=lo,
                    )
                    .exclude(pk=b.pk)
                    .exists()
                )
                facts = _facts(
                    b.project,
                    f"acceptance:{b.pk}",
                    lo,
                    hi,
                    billing.pm_id if billing else None,
                    overlap=overlap,
                )
                facts["sources"].append(f"acceptance:{b.pk}:v{b.version}")
                if billing:
                    facts["sources"].append(f"billing-request:{billing.pk}:pm:{billing.pm_id}")
                cached[b.pk] = facts
            facts = cached[b.pk]
            local_issues = list(facts["issues"])
            accepted = share = None
            if not invoice.confirmed_at or not invoice.confirmed_by_id:
                local_issues.append("发票尚无财务确认记录，不能认领")
            elif b.period_end and b.period_end > invoice.issued_on:
                local_issues.append("交付期间晚于开票日，请核实验收依据")
            elif (
                not b.tax_confirmed_at
                or not invoice.is_tax_inclusive_verified
                or invoice.is_tax_inclusive is None
                or b.amount <= 0
            ):
                local_issues.append("缺少已确认的原单/票面税口径或验收金额")
            elif b.tax_basis == "EXCLUSIVE":
                accepted = line.amount / TAX if invoice.is_tax_inclusive else line.amount
            elif b.tax_basis == "INCLUSIVE" and invoice.is_tax_inclusive:
                accepted = line.amount
            else:
                local_issues.append("票面与原单税口径不一致，请财务核实")
            if accepted is not None:
                share = accepted / b.amount
                if share > ONE:
                    local_issues.append("单笔开票超过本次验收金额")
            inputs.append(
                {
                    **facts,
                    "issues": local_issues,
                    "source": f"invoice:{invoice.pk}",
                    "line": f"allocation:{line.pk}",
                    "day": str(invoice.issued_on),
                    "face": line.amount,
                    "tax_basis": b.tax_basis or "",
                    "income": accepted / TAX if accepted is not None else None,
                    "cost_share": share,
                    "sources": [*facts["sources"], f"invoice:{invoice.pk}:v{invoice.version}"],
                }
            )
    # 已确认的最终失败版本给试标成本一个独立、可防重的无票财务来源。
    begin = datetime.combine(start, time.min, ZONE)
    after = datetime.combine(end_exclusive, time.min, ZONE)
    latest = ProjectTrialResultRevision.objects.filter(trial_id=OuterRef("pk")).order_by(
        "-revision"
    )
    trials = (
        ProjectTrial.objects.filter(result="FAILURE", project__isnull=False)
        .annotate(last_result=Subquery(latest.values("recorded_at")[:1]))
        .filter(
            Q(last_result__gte=begin, last_result__lt=after)
            | Q(last_result__isnull=True, first_result_at__gte=begin, first_result_at__lt=after)
        )
        .select_related("project__parent")
        .order_by("pk")
    )
    for t in trials:
        day = timezone.localdate(t.last_result or t.first_result_at, ZONE)
        lo = timezone.localdate(t.started_at, ZONE) if t.started_at else t.project.started_on
        # 有已验收开票的试标不作为“无票亏损”再扣一次；有重叠人工核对而不静默跳过。
        overlap = bool(
            lo
            and AcceptanceBatch.objects.filter(
                project=t.project, status="ACCEPTED", period_start__lte=day, period_end__gte=lo
            ).exists()
        )
        facts = _facts(t.project, f"trial:{t.pk}", lo, day, None, overlap=overlap)
        if overlap:
            facts["issues"].append("试标期间与已验收期间重叠，请核实未中标亏损的归属")
        facts["sources"].append(f"trial:{t.pk}:v{t.version}")
        inputs.append(
            {
                **facts,
                "source": f"trial:{t.pk}",
                "line": f"trial:{t.pk}",
                "day": str(day),
                "face": Decimal(0),
                "tax_basis": "NO_INVOICE",
                "income": Decimal(0),
                "cost_share": ONE,
            }
        )
    return {"lines": inputs, "issues": issues}
