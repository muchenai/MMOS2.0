"""Batch facts owned by a single acceptance read, never reused after writes."""

from decimal import Decimal

from django.db.models import Exists, OuterRef, Sum

from modules.iam.services import user_display_names

from ..models import ProjectQuote
from ..models.settlement import InvoiceAllocation, ReceiptAllocation
from .acceptance_company import CompanyReadFacts

ZERO = Decimal("0.00")


def acceptance_amount_vetoes(project, authorization):
    return {
        code
        for code in (
            "view_quotation",
            "view_operating_value",
            "view_operating_cost",
            "view_operating_profit",
            "view_settlement_invoice",
            "view_settlement_receipt",
        )
        if authorization.explicitly_denied("annotation." + code, owner_person_id=project.pm_id)
    }


def redact_acceptance_originals(row, vetoes):
    if not vetoes:
        return row
    # Documents and revision snapshots can contain multiple monetary fields.
    return {
        **row,
        "material_url": "",
        "evidence_url": "",
        "acceptance_url": "",
        "evidence_file_id": None,
        "acceptance_file_id": None,
        "evidence_file_name": "",
        "acceptance_file_name": "",
        "revisions": [],
        "submitted_values": None,
        "can_view_history": False,
    }


def preserve_redacted_originals(actor, batch, data):
    from .project_read_authorization import ProjectReadAuthorization

    # An editor cannot distinguish a withheld attachment from an empty attachment.
    cleared = [
        key
        for key in ("evidence_file_id", "acceptance_file_id", "acceptance_url", "material_url")
        if key in data and not data[key] and getattr(batch, key)
    ]
    if cleared and acceptance_amount_vetoes(batch.project, ProjectReadAuthorization(actor)):
        for key in cleared:
            data.pop(key)


def acceptance_read_rows(rows):
    from .acceptance_eligibility import supplementary_projects

    return (
        rows.annotate(
            _can_supplement_acceptance=Exists(
                supplementary_projects().filter(pk=OuterRef("project_id"))
            )
        )
        .select_related(
            "project__customer",
            "project__pm",
            "evidence_file",
            "acceptance_file",
            "billing_request",
            "approval_group_member",
        )
        .prefetch_related("events")
    )


class AcceptanceReadProjection:
    def __init__(self, batches, authorization, *, projects=()):
        self.authorization = authorization
        self.company_facts = CompanyReadFacts(batches)
        self.names = user_display_names(
            [batch.recorded_by_id for batch in batches]
            + [event.recorded_by_id for batch in batches for event in batch.events.all()]
        )
        ids = [batch.pk for batch in batches]
        from modules.approval.services import business_task_ids

        self.review_tasks = business_task_ids(
            approval_type="PROJECT_ACCEPTANCE",
            object_ids=[
                batch.pk
                for batch in batches
                if batch.workflow_version == 2 and batch.status == "SUBMITTED"
            ],
        )
        from ..models import QuotationAdjustment

        self.pending_adjustments = set(
            QuotationAdjustment.objects.filter(batch_id__in=ids, status="OPEN").values_list(
                "batch_id", flat=True
            )
        )
        self.invoiced = (
            dict(
                InvoiceAllocation.objects.filter(batch_id__in=ids, invoice__status="ISSUED")
                .order_by()
                .values("batch_id")
                .annotate(total=Sum("amount"))
                .values_list("batch_id", "total")
            )
            if ids
            else {}
        )
        v2_ids = [batch.pk for batch in batches if batch.workflow_version == 2]
        self.received = (
            dict(
                ReceiptAllocation.objects.filter(
                    receivable__batch_id__in=v2_ids,
                    receivable__invoice_allocation__invoice__status="ISSUED",
                    status="POSTED",
                    receipt__status="POSTED",
                )
                .order_by()
                .values("receivable__batch_id")
                .annotate(total=Sum("amount"))
                .values_list("receivable__batch_id", "total")
            )
            if v2_ids
            else {}
        )
        source_projects = {batch.project_id for batch in batches if batch.workflow_version == 2} | {
            project.pk for project in projects if project.commercial_workflow_version == 2
        }
        self.quotes = (
            {
                quote.project_id: quote
                for quote in ProjectQuote.objects.filter(
                    project_id__in=source_projects, status="SUCCEEDED", is_legacy=False
                )
                .order_by("project_id", "-round")
                .distinct("project_id")
            }
            if source_projects
            else {}
        )

    def source(self, project):
        from .acceptance_v2 import acceptance_source

        return acceptance_source(project, quote=self.quotes.get(project.pk))

    def finance_status(self, batch, request):
        from .acceptance_billing import batch_finance_status

        return batch_finance_status(
            batch,
            request,
            amounts=(self.invoiced.get(batch.pk, ZERO), self.received.get(batch.pk, ZERO)),
            adjustment_pending=batch.pk in self.pending_adjustments,
        )
