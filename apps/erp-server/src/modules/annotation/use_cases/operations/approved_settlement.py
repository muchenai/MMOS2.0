"""Project-payment facts for operating cost and the separately authorized approval view."""

from collections import defaultdict
from contextlib import suppress
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from fractions import Fraction
from zoneinfo import ZoneInfo

from django.core.exceptions import PermissionDenied
from django.db.models import F, Q

from modules.iam.services import finance_field_access, part_time_settlement_all_allowed
from modules.integration.models import FinanceApprovalRecord
from modules.integration.services import part_time_settlement_records

from ...models import PartTimeApprovalCost
from .formulas import FormulaResult


def approved_settlement_projection(actor, project, *, date_from=None, date_to=None):
    empty = {
        "value": None,
        "subtotal": None,
        "currency": None,
        "complete": False,
        "confirmed": False,
        "issues": [],
        "permitted": False,
        "record_count": 0,
        "undated_count": 0,
        "undated_amount": None,
        "period_complete": False,
        "pending_count": 0,
    }
    try:
        records = part_time_settlement_records(actor)
        if not part_time_settlement_all_allowed(actor):
            access = finance_field_access(actor, "finance_approval")
            if any(access[key]["read"] != "full" for key in ("approved_amount", "currency")):
                return empty
    except PermissionDenied:
        return empty
    rows = PartTimeApprovalCost.objects.filter(
        project=project, record__project=project, record__conclusion="APPROVED", record__in=records
    )
    pending_rows = records.filter(
        project=project, conclusion="APPROVED", parttimeapprovalcost__isnull=True
    )
    pending = 0
    for record in pending_rows.select_related(None).only(
        "approved_snapshot", "approved_generation"
    ):
        # Only frozen native end evidence supplies a coherent attribution. Old
        # rows awaiting adoption and missing native dates remain unknown gaps.
        stamp = record.approved_snapshot.get("application", {}).get("source_end_time")
        day = _approval_day(stamp) if record.approved_generation else None
        if date_from is None or day is None or date_from <= day <= date_to:
            pending += 1
    undated = list(rows.filter(cost_date__isnull=True))
    selected = list(
        rows if date_from is None else rows.filter(cost_date__range=(date_from, date_to))
    )
    relevant = selected + (undated if date_from is not None else [])
    currencies = {row.currency for row in relevant}
    consistent = len(currencies) <= 1
    gap = bool(undated) and date_from is not None
    total = sum((row.amount for row in selected), Decimal("0.00"))
    unknown = sum((row.amount for row in undated), Decimal("0.00"))
    return {
        **empty,
        "permitted": True,
        "confirmed": True,
        "value": str(total) if consistent and not gap and not pending else None,
        "subtotal": str(total) if consistent else None,
        "currency": next(iter(currencies)) if len(currencies) == 1 else None,
        "complete": consistent and not gap and not pending,
        "period_complete": not undated and not pending,
        "pending_count": pending,
        "record_count": len(relevant),
        "undated_count": len(undated),
        "undated_amount": str(unknown) if consistent else None,
        "issues": (["incomplete:approval_cost_date"] if gap else [])
        + (["incomplete:approval_cost_processing"] if pending else [])
        + ([] if consistent else ["incompatible:approval_cost_currency"]),
    }


def _approval_day(stamp):
    if type(stamp) is int and stamp > 0:
        with suppress(OverflowError, OSError, ValueError):
            return (
                datetime.fromtimestamp(stamp / 1000, tz=UTC)
                .astimezone(ZoneInfo("Asia/Shanghai"))
                .date()
            )
    return None


def dated_project_payments():
    """Only a dated, bound project payment can establish a report week."""
    return PartTimeApprovalCost.objects.filter(
        record__approval_type="PROJECT_PAYMENT",
        record__conclusion="APPROVED",
        record__project_match="MATCHED",
        record__project_id=F("project_id"),
        cost_date__isnull=False,
    )


def _native_period(start, end):
    zone = ZoneInfo("Asia/Shanghai")
    lo = datetime.combine(start, time.min, zone)
    hi = datetime.combine(end + timedelta(days=1), time.min, zone)
    return Q(
        approved_snapshot__application__source_end_time__gte=int(lo.timestamp()) * 1000,
        approved_snapshot__application__source_end_time__lt=int(hi.timestamp()) * 1000,
    )


def pending_payment_days(project_ids, start, end):
    rows = (
        FinanceApprovalRecord.objects.filter(
            _native_period(start, end),
            project_id__in=project_ids,
            approval_type="PROJECT_PAYMENT",
            conclusion="APPROVED",
            approved_generation__gt=0,
            parttimeapprovalcost__isnull=True,
        )
        .values_list("project_id", "approved_snapshot__application__source_end_time")
        .distinct()
    )
    return [(pk, day) for pk, stamp in rows if (day := _approval_day(stamp)) is not None]


def _payment_issue(record, fact, day):
    marker = getattr(record, "parttimeapprovalcostprocessing", None)
    if (
        not fact
        or not marker
        or marker.state != "SUCCEEDED"
        or marker.generation != record.approved_generation
    ):
        return "incomplete:approval_cost_processing"
    identity = {
        "app_id": record.app_id,
        "tenant_key": record.tenant_key,
        "approval_code": record.source_approval_code,
        "instance_code": record.source_instance_code,
    }
    if (
        fact.source_identity != identity
        or not all(identity.values())
        or fact.project_id != record.project_id
        or record.frozen_project != record.project_id
        or record.frozen_match != "MATCHED"
        or record.project_match != "MATCHED"
        or not 0 < fact.generation <= record.approved_generation
        or fact.amount != record.approved_amount
        or fact.currency != record.currency
    ):
        return "incomplete:approval_cost_processing"
    if fact.cost_date is None or day != fact.cost_date:
        return "incomplete:approval_cost_date"
    if fact.currency != "CNY":
        return "incompatible:approval_cost_currency"
    return None


class OperatingPayments:
    """One batch of dated amounts and attribution gaps for the selected reports."""

    def __init__(self, project_ids, periods):
        # Stored undated facts and unprocessed records lacking a usable native
        # timestamp can affect every selected period. Read other pending rows
        # only for the requested windows.
        stamp = "approved_snapshot__application__source_end_time"
        known_stamp = Q(
            approved_generation__gt=0,
            **{
                stamp + "__gt": 0,
                stamp + "__lte": 253402271999999,
                stamp + "__regex": r"^[0-9]+$",
            },
        )
        dates = Q(
            parttimeapprovalcost__isnull=False, parttimeapprovalcost__cost_date__isnull=True
        ) | (
            Q(parttimeapprovalcost__isnull=True) & (Q(**{stamp + "__isnull": True}) | ~known_stamp)
        )
        for start, end in periods:
            dates |= Q(parttimeapprovalcost__cost_date__range=(start, end)) | (
                Q(parttimeapprovalcost__isnull=True) & _native_period(start, end)
            )
        rows = (
            FinanceApprovalRecord.objects.filter(
                dates,
                project_id__in=project_ids,
                approval_type="PROJECT_PAYMENT",
                conclusion="APPROVED",
            )
            .annotate(
                frozen_project=F("approved_snapshot__project_id"),
                frozen_match=F("approved_snapshot__project_match"),
                native_stamp=F("approved_snapshot__application__source_end_time"),
            )
            .select_related("parttimeapprovalcost", "parttimeapprovalcostprocessing")
            .only(
                "app_id",
                "tenant_key",
                "source_approval_code",
                "source_instance_code",
                "project_id",
                "project_match",
                "approved_generation",
                "approved_amount",
                "currency",
                "parttimeapprovalcost__amount",
                "parttimeapprovalcost__project_id",
                "parttimeapprovalcost__currency",
                "parttimeapprovalcost__cost_date",
                "parttimeapprovalcost__generation",
                "parttimeapprovalcost__source_identity",
                "parttimeapprovalcostprocessing__generation",
                "parttimeapprovalcostprocessing__state",
            )
            .order_by("pk")
        )
        self.days = defaultdict(dict)
        self.lineage = defaultdict(list)
        for record in rows:
            fact = getattr(record, "parttimeapprovalcost", None)
            native_day = _approval_day(record.native_stamp) if record.approved_generation else None
            day = fact.cost_date if fact else native_day
            issue = _payment_issue(record, fact, native_day)
            self.lineage[record.project_id].append((day, record.pk, record.approved_generation))
            project_days = self.days[record.project_id]
            previous = project_days.get(day, FormulaResult(Fraction(0)))
            issues = tuple(dict.fromkeys(previous.issues + ((issue,) if issue else ())))
            project_days[day] = FormulaResult(
                None if issues else previous.value + Fraction(fact.amount), issues
            )

    def costs_for(self, project_id, start, end):
        days = self.days[project_id]
        result = {day: cost for day, cost in days.items() if day and start <= day <= end}
        if None in days:
            for offset in range((end - start).days + 1):
                day = start + timedelta(days=offset)
                issues = result[day].issues if day in result else ()
                result[day] = FormulaResult(None, tuple(dict.fromkeys(issues + days[None].issues)))
        return result
