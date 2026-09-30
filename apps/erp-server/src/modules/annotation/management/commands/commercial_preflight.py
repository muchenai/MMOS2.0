"""Aggregate-only inventory before opting projects into the new commercial flow."""

import json

from django.core.management.base import BaseCommand
from django.db import connection, transaction
from django.db.models import Count, Exists, OuterRef

from modules.annotation.models import Project, ProjectQuote
from modules.annotation.models.acceptance import AcceptanceBatch
from modules.annotation.models.settlement import SettlementInvoice, SettlementReceipt
from modules.annotation.models.trials import ProjectTrial


def status_counts(queryset):
    return dict(
        queryset.order_by()
        .values("status")
        .annotate(total=Count("pk"))
        .values_list("status", "total")
    )


def legacy_quote_count():
    # This command also runs before the additive migration has been applied.
    with connection.cursor() as cursor:
        fields = connection.introspection.get_table_description(cursor, "project_quote")
    rows = ProjectQuote.objects.all()
    if any(field.name == "is_legacy" for field in fields):
        rows = rows.filter(is_legacy=True)
    return rows.count()


class Command(BaseCommand):
    help = "Read-only quotation/acceptance migration inventory; never backfills or migrates data."

    def handle(self, *args, **options):
        # A consistent read-only snapshot protects this operator command against
        # accidental future writes and inconsistent counts during normal traffic.
        with transaction.atomic():
            with connection.cursor() as cursor:
                # Tests already own an outer transaction; production owns this one.
                if connection.vendor == "postgresql" and not connection.savepoint_ids:
                    cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            quoting = Project.objects.filter(status="QUOTING")
            successful_trial = ProjectTrial.objects.filter(
                project_id=OuterRef("pk"), status="SUCCEEDED", result="SUCCESS"
            )
            invoices = SettlementInvoice.objects.filter(project_id=OuterRef("pk"))
            receipts = SettlementReceipt.objects.filter(project_id=OuterRef("pk"))
            report = {
                "report_version": 1,
                "automatic_migration_authorized": False,
                "projects": status_counts(Project.objects.all()),
                "legacy_quote_rows": legacy_quote_count(),
                "quoting_missing_trial_success": quoting.annotate(
                    has_success=Exists(successful_trial)
                )
                .filter(has_success=False)
                .count(),
                "quoting_with_financial_records": quoting.annotate(
                    has_invoice=Exists(invoices), has_receipt=Exists(receipts)
                )
                .exclude(has_invoice=False, has_receipt=False)
                .count(),
                "acceptance_batches": status_counts(AcceptanceBatch.objects.all()),
                "acceptance_missing_evidence_link": AcceptanceBatch.objects.filter(
                    evidence_url=""
                ).count(),
                "invoices": status_counts(SettlementInvoice.objects.all()),
                "receipts": status_counts(SettlementReceipt.objects.all()),
                "limitations": [
                    "JSON quote rows require manual source verification; none are auto-linked.",
                    "Empty inventory is not authorization to switch existing project workflows.",
                    "Missing V2 periods, quantity and uploaded evidence cannot be inferred.",
                ],
            }
        self.stdout.write(json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2))
