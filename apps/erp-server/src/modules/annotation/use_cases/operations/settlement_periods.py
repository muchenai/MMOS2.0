"""分期结算的收入事实：验收、开票、到账使用各自的业务日期。"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal, localcontext

from django.db.models import Q
from django.utils import timezone

from ...models import AcceptanceBatch, InvoiceAllocation, ReceiptAllocation
from .access import SHANGHAI

CENT = Decimal("0.01")
ZERO = Decimal("0.00")


@dataclass
class IncomeFacts:
    acceptance: Decimal = ZERO
    output: Decimal = ZERO
    invoiced: Decimal = ZERO
    received: Decimal = ZERO
    issues: dict = field(default_factory=lambda: defaultdict(set))
    batches: list = field(default_factory=list)


def allocate_net_amount(invoice, lines):
    """先核对整票再分摊；同额时用分配主键确定唯一尾差归属。"""
    if not lines or invoice.amount <= 0 or sum(line.amount for line in lines) != invoice.amount:
        return {}, "inconsistent:invoice_allocations"
    if not (
        invoice.is_tax_inclusive
        and invoice.is_tax_inclusive_verified
        and invoice.tax_rate is not None
        and invoice.net_amount is not None
        and 0 <= invoice.net_amount <= invoice.amount
    ):
        return {}, "missing:invoice_net_amount"
    # 18 位金额的乘积可能超过默认的 28 位精度。
    with localcontext() as ctx:
        ctx.prec = 48
        amounts = {
            line.pk: (invoice.net_amount * line.amount / invoice.amount).quantize(
                CENT, rounding=ROUND_HALF_UP
            )
            for line in lines
        }
        winner = max(lines, key=lambda line: (line.amount, -line.pk))
        amounts[winner.pk] += invoice.net_amount - sum(amounts.values())
    if any(a < 0 for a in amounts.values()) or sum(amounts.values()) != invoice.net_amount:
        return {}, "inconsistent:invoice_allocations"
    return amounts, None


def income_facts(project_ids, period, *, selected_day=None):
    """内部门面，调用方负责项目及字段授权；不返回同票其他项目明细。"""
    project_ids = set(project_ids)
    rows = defaultdict(IncomeFacts)
    begin = datetime.combine(period.start, time.min, SHANGHAI)
    after = datetime.combine(period.end + timedelta(days=1), time.min, SHANGHAI)
    batches = (
        AcceptanceBatch.objects.filter(project_id__in=project_ids, status="ACCEPTED")
        .filter(
            Q(workflow_version=2, approved_at__gte=begin, approved_at__lt=after)
            | Q(workflow_version=1, confirmed_on__range=(period.start, period.end))
        )
        .order_by("pk")
    )
    for b in batches:
        day = (
            timezone.localdate(b.approved_at, SHANGHAI)
            if b.workflow_version == 2
            else b.confirmed_on
        )
        if selected_day and not selected_day(b.project_id, day):
            continue
        facts = rows[b.project_id, day.replace(day=1)]
        net = None
        if b.tax_confirmed_at and b.tax_basis == "EXCLUSIVE":
            net = b.amount
        elif b.tax_confirmed_at and b.tax_basis == "INCLUSIVE" and b.tax_amount is not None:
            net = b.amount - b.tax_amount
        if net is None:
            facts.issues["acceptance"].add("missing:acceptance_tax")
        else:
            facts.acceptance += net
        facts.batches.append(
            {
                "id": b.pk,
                "number": b.acceptance_no,
                "period_start": b.period_start,
                "period_end": b.period_end,
                "approved_on": day,
                "amount": str(b.amount),
                "tax_basis": b.tax_basis,
                "tax_amount": str(b.tax_amount) if b.tax_amount is not None else None,
                "net_amount": str(net) if net is not None else None,
            }
        )
    involved = InvoiceAllocation.objects.filter(
        batch__project_id__in=project_ids,
        batch__status="ACCEPTED",
        invoice__status="ISSUED",
        invoice__issued_on__range=(period.start, period.end),
    ).values("invoice_id")
    invoices = defaultdict(list)
    for line in InvoiceAllocation.objects.filter(invoice_id__in=involved).select_related(
        "invoice", "batch"
    ):
        invoices[line.invoice_id].append(line)
    for lines in invoices.values():
        invoice = lines[0].invoice
        amounts, issue = allocate_net_amount(invoice, lines)
        for line in lines:
            if line.batch.project_id not in project_ids or line.batch.status != "ACCEPTED":
                continue
            if selected_day and not selected_day(line.batch.project_id, invoice.issued_on):
                continue
            facts = rows[line.batch.project_id, invoice.issued_on.replace(day=1)]
            facts.invoiced += line.amount
            if issue:
                facts.issues["output"].add(issue)
                if issue == "inconsistent:invoice_allocations":
                    facts.issues["invoiced"].add(issue)
            else:
                facts.output += amounts[line.pk]
    receipts = ReceiptAllocation.objects.filter(
        status="POSTED",
        receipt__status="POSTED",
        receipt__received_on__range=(period.start, period.end),
        receivable__invoice_allocation__invoice__status="ISSUED",
        receivable__batch__status="ACCEPTED",
        receivable__batch__project_id__in=project_ids,
    ).values_list("receivable__batch__project_id", "receipt__received_on", "amount")
    for project_id, day, amount in receipts:
        if not selected_day or selected_day(project_id, day):
            rows[project_id, day.replace(day=1)].received += amount
    return rows
