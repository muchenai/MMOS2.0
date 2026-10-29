"""Read-only revision7 inventory; classifications are evidence, never migration decisions."""

from collections import defaultdict
from decimal import Decimal

from django.db import connection, transaction
from django.db.models import Sum
from django.db.models.functions import Coalesce

from .models import (
    AcceptanceBatch,
    AcceptanceBillingRequest,
    AcceptanceEvent,
    Project,
    ProjectInitiationRequest,
    ProjectQuote,
    ProjectRequirement,
    ProjectStatusHistory,
    ProjectTrial,
)
from .models.settlement import InvoiceAllocation, SettlementInvoice


def _flow_versions(model):
    # A deployed database may not yet have T01's additive field. Never infer its
    # value from commercial_workflow_version or the unrelated optimistic version.
    with connection.cursor() as cursor:
        columns = connection.introspection.get_table_description(cursor, model._meta.db_table)
    if any(field.name == "flow_revision" for field in columns) and any(
        field.name == "flow_revision" for field in model._meta.fields
    ):
        return dict(model.objects.values_list("pk", "flow_revision"))
    return dict.fromkeys(model.objects.values_list("pk", flat=True), "UNVERSIONED")


def _inventory(
    rows, revisions, *, project_ids=None, commercial_versions=None, acceptance_versions=None
):
    ids = sorted(set(rows))
    groups = defaultdict(list)
    for row_id in ids:
        project_id = project_ids.get(row_id) if project_ids is not None else row_id
        revision = revisions.get(row_id, "UNVERSIONED")
        commercial = (commercial_versions or {}).get(project_id)
        groups[(revision, commercial, (acceptance_versions or {}).get(row_id))].append(row_id)
    return {
        "count": len(ids),
        "ids": ids,
        "by_workflow": [
            {
                "flow_revision": revision,
                "commercial_workflow_version": commercial,
                "acceptance_workflow_version": acceptance,
                "count": len(group),
                "ids": group,
            }
            for (revision, commercial, acceptance), group in sorted(
                groups.items(), key=lambda item: str(item[0])
            )
        ],
    }


def _terminal_inventory(project_revisions):
    projects = list(
        Project.objects.filter(status__in=["DELIVERY_COMPLETED", "CLOSED"])
        .order_by("pk")
        .values("pk", "status", "commercial_workflow_version", "ended_on")
    )
    ids = [row["pk"] for row in projects]
    history = defaultdict(list)
    for row in (
        ProjectStatusHistory.objects.filter(project_id__in=ids)
        .order_by("pk")
        .values("pk", "project_id", "from_status", "to_status")
    ):
        history[row["project_id"]].append(
            {
                "history_id": row["pk"],
                "from_status": row["from_status"],
                "to_status": row["to_status"],
            }
        )
    events = defaultdict(list)
    for batch_id, event_id in (
        AcceptanceEvent.objects.filter(
            batch__project_id__in=ids, batch__is_final=True, action="APPROVE"
        )
        .order_by("pk")
        .values_list("batch_id", "pk")
    ):
        events[batch_id].append(event_id)
    billing = {
        row["batch_id"]: row
        for row in AcceptanceBillingRequest.objects.filter(
            batch__project_id__in=ids, batch__is_final=True
        ).values("pk", "batch_id", "source_event_id", "status")
    }
    finals = defaultdict(list)
    for row in (
        AcceptanceBatch.objects.filter(project_id__in=ids, is_final=True)
        .order_by("pk")
        .values("pk", "project_id", "status", "workflow_version", "approved_at")
    ):
        request = billing.get(row["pk"], {})
        finals[row["project_id"]].append(
            {
                "acceptance_id": row["pk"],
                "status": row["status"],
                "acceptance_workflow_version": row["workflow_version"],
                "approved_at_present": row["approved_at"] is not None,
                "approval_event_ids": events[row["pk"]],
                "billing_request_id": request.get("pk"),
                "billing_source_event_id": request.get("source_event_id"),
                "billing_status": request.get("status"),
            }
        )
    return [
        {
            "project_id": row["pk"],
            "status": row["status"],
            "flow_revision": project_revisions[row["pk"]],
            "commercial_workflow_version": row["commercial_workflow_version"],
            "ended_on": row["ended_on"].isoformat() if row["ended_on"] else None,
            "history_source": "RECORDED_TRANSITIONS" if history[row["pk"]] else "MISSING",
            "history": history[row["pk"]],
            "final_acceptances": finals[row["pk"]],
        }
        for row in projects
    ]


def project_flow_rev7_preflight():
    """Produce a deterministic snapshot without invoking write-capable read projections."""
    with transaction.atomic():
        if connection.vendor == "postgresql" and not connection.savepoint_ids:
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        project_revisions = _flow_versions(Project)
        requirement_revisions = _flow_versions(ProjectRequirement)
        application_revisions = _flow_versions(ProjectInitiationRequest)
        commercial = dict(Project.objects.values_list("pk", "commercial_workflow_version"))
        categories = {}

        def collect(name, queryset, revisions, *, project_ids=None, project_context=False):
            acceptance_versions = None
            if queryset.model == AcceptanceBatch:
                acceptance_versions = dict(queryset.values_list("pk", "workflow_version"))
            elif queryset.model == AcceptanceBillingRequest:
                acceptance_versions = dict(queryset.values_list("pk", "batch__workflow_version"))
            categories[name] = _inventory(
                queryset.values_list("pk", flat=True),
                revisions,
                project_ids=project_ids,
                commercial_versions=commercial if project_context else None,
                acceptance_versions=acceptance_versions,
            )

        collect(
            "claiming_requirements",
            ProjectRequirement.objects.filter(status="CLAIMING"),
            requirement_revisions,
        )
        collect(
            "requirements_with_withdrawn_applications",
            ProjectRequirement.objects.filter(initiation_requests__status="WITHDRAWN"),
            requirement_revisions,
        )
        collect(
            "unpublished_requirements",
            ProjectRequirement.objects.filter(unpublished_at__isnull=False),
            requirement_revisions,
        )
        collect(
            "ordinary_drafts",
            ProjectInitiationRequest.objects.filter(
                project_type="ORDINARY", status__in=["EDITING", "RETURNED"]
            ),
            application_revisions,
        )
        collect(
            "pending_subprojects",
            ProjectInitiationRequest.objects.filter(project_type="SUBPROJECT", status="SUBMITTED"),
            application_revisions,
        )
        for status in ("DELIVERY_COMPLETED", "CLOSED"):
            for missing in (False, True):
                date_class = "without_end_date" if missing else "with_end_date"
                collect(
                    f"{status.lower()}_{date_class}",
                    Project.objects.filter(status=status, ended_on__isnull=missing),
                    project_revisions,
                    project_context=True,
                )
        quotes = dict(ProjectQuote.objects.values_list("pk", "project_id"))
        collect(
            "pending_quotes",
            ProjectQuote.objects.filter(status="SUBMITTED"),
            {
                pk: project_revisions.get(project_id, "UNVERSIONED")
                for pk, project_id in quotes.items()
            },
            project_ids=quotes,
            project_context=True,
        )
        failed = ProjectTrial.objects.filter(result="FAILURE").values("project_id")
        collect(
            "failed_trial_ended_projects",
            Project.objects.filter(status="ENDED", pk__in=failed),
            project_revisions,
            project_context=True,
        )
        running = Project.objects.filter(status__in=["OPERATING", "PAUSED"])
        operated = ProjectStatusHistory.objects.filter(to_status="OPERATING").values("project_id")
        missing_links = Project.objects.filter(management_document_url="").filter(
            pk__in=running.values("pk").union(operated)
        )
        collect(
            "running_projects_missing_link", missing_links, project_revisions, project_context=True
        )
        batches = dict(AcceptanceBatch.objects.values_list("pk", "project_id"))
        batch_revisions = {pk: project_revisions[project_id] for pk, project_id in batches.items()}
        collect(
            "processing_acceptances",
            AcceptanceBatch.objects.filter(status="PROCESSING"),
            batch_revisions,
            project_ids=batches,
            project_context=True,
        )
        allocated = dict(
            InvoiceAllocation.objects.filter(invoice__status="ISSUED")
            .order_by()
            .values("batch_id")
            .annotate(total=Sum("amount"))
            .values_list("batch_id", "total")
        )
        targets = dict(AcceptanceBatch.objects.values_list("pk", "amount"))
        requests = list(
            AcceptanceBillingRequest.objects.annotate(
                target=Coalesce("current_target_amount", "amount")
            ).values("pk", "batch_id", "project_id", "target")
        )
        for request in requests:
            targets[request["batch_id"]] = request["target"]
        partial = [pk for pk, amount in allocated.items() if Decimal(0) < amount < targets[pk]]
        collect(
            "partially_invoiced_acceptances",
            AcceptanceBatch.objects.filter(pk__in=partial),
            batch_revisions,
            project_ids=batches,
            project_context=True,
        )
        collect(
            "invoiced_without_handover_acceptances",
            AcceptanceBatch.objects.filter(pk__in=allocated, billing_request__isnull=True),
            batch_revisions,
            project_ids=batches,
            project_context=True,
        )
        unallocated_invoices = SettlementInvoice.objects.filter(
            status="ISSUED", allocations__isnull=True
        )
        invoices = dict(unallocated_invoices.values_list("pk", "project_id"))
        collect(
            "unallocated_issued_invoices",
            unallocated_invoices,
            {
                pk: project_revisions.get(project_id, "UNVERSIONED")
                for pk, project_id in invoices.items()
            },
            project_ids=invoices,
            project_context=True,
        )
        billing_projects = {row["pk"]: row["project_id"] for row in requests}
        collect(
            "zero_amount_billing_requests",
            AcceptanceBillingRequest.objects.filter(
                pk__in=[row["pk"] for row in requests if row["target"] == 0]
            ),
            {pk: project_revisions[project_id] for pk, project_id in billing_projects.items()},
            project_ids=billing_projects,
            project_context=True,
        )
        collect(
            "zero_amount_acceptances",
            AcceptanceBatch.objects.filter(amount=0),
            batch_revisions,
            project_ids=batches,
            project_context=True,
        )
        return {
            "report_version": 1,
            "automatic_migration_authorized": False,
            "categories": categories,
            "terminal_projects": _terminal_inventory(project_revisions),
            "limitations": [
                "Commercial and acceptance versions are not the project flow revision.",
                "UNVERSIONED means no persisted flow revision is available; none is inferred.",
                "Draft exemption is unverified; current permissions are not historical facts.",
                "Preinvoice candidates need manual source verification; intent is unknown.",
                "Transitions do not identify deployment origin; compare deployment evidence.",
                "Approval times, events and handovers do not authorize migration.",
                "First execution time is not inferred from started_on or inventory execution time.",
                "Empty inventory is not authorization to switch existing workflows.",
            ],
        }
