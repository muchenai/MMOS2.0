"""No financial or acceptance information through project projections."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from tests.test_granular_settlement import facts

from finance_test_helpers import grant_finance
from granular_helpers import grant_operation
from granular_settlement_helpers import create_settlement_context
from modules.annotation import services
from modules.annotation.models import ProjectInitiationRequest
from modules.audit.services import record_business_operation
from modules.iam.models import BusinessPermissionCutover

pytestmark = pytest.mark.django_db


def history_context(settings):
    ctx = create_settlement_context(settings)
    ProjectInitiationRequest.objects.create(
        project=ctx.project, snapshot={"private": "application-secret"}
    )
    grant_operation(ctx.person, "annotation.view_project_history", "self")
    return ctx


def test_historical_nullable_initiation_actor_is_readable_in_legacy(settings):
    ctx = history_context(settings)
    BusinessPermissionCutover.objects.filter(pk=1).update(mode="LEGACY")
    ctx.actor.is_superuser = True
    ctx.actor.save(update_fields=["is_superuser"])
    application = services.project_history(ctx.actor, ctx.project.pk)["application"]
    assert application["actor_id"] is None
    assert application["actor_name"] == "系统/未认证"


def test_project_detail_list_and_acceptance_filter_hide_private_facts(settings):
    ctx = create_settlement_context(settings)
    ctx.batch.status = "SUBMITTED"
    ctx.batch.material_url = "https://example.com/private-acceptance"
    ctx.batch.save(update_fields=["status", "material_url"])
    _, due, _, _ = facts(ctx)
    due.due_date = timezone.localdate() - timedelta(days=1)
    due.save(update_fields=["due_date"])
    detail = services.project_detail(ctx.actor, ctx.project.pk)
    assert detail["acceptance_summary"] == "不可见"
    assert detail["invoice_status"] == detail["receipt_status"] == "HIDDEN"
    assert detail["overdue_amount"] is None
    assert detail["can_view_acceptance"] is False
    assert detail["can_view_settlement_summary"] is False
    assert services.projects(ctx.actor, pending_acceptance=True)["count"] == 0
    assert services.projects(ctx.actor, invoice_status="PARTIAL")["count"] == 0
    grant_operation(ctx.person, "annotation.view_acceptance", "self")
    assert services.projects(ctx.actor, pending_acceptance=True)["count"] == 1
    grant_operation(ctx.person, "annotation.view_settlement_summary", "self")
    assert services.projects(ctx.actor, invoice_status="PARTIAL")["count"] == 0
    assert services.projects(ctx.actor, receipt_status="PARTIAL")["count"] == 0
    assert services.projects(ctx.actor, overdue_only=True)["count"] == 0
    grant_operation(ctx.person, "annotation.view_settlement_invoice", "self")
    assert services.projects(ctx.actor, invoice_status="PARTIAL")["count"] == 1
    assert services.projects(ctx.actor, receipt_status="PARTIAL")["count"] == 0
    assert (
        services.projects(ctx.actor, invoice_status="PARTIAL", receipt_status="PARTIAL")["count"]
        == 0
    )
    grant_operation(ctx.person, "annotation.view_settlement_receipt", "self")
    assert services.projects(ctx.actor, receipt_status="PARTIAL")["count"] == 1
    assert services.projects(ctx.actor, overdue_only=True)["count"] == 0
    grant_operation(ctx.person, "annotation.view_settlement_receivable", "self")
    assert services.projects(ctx.actor, overdue_only=True)["count"] == 1
    ctx.project.pm = ctx.other_person
    ctx.project.save(update_fields=["pm"])
    assert services.projects(ctx.actor, invoice_status="PARTIAL")["count"] == 0
    assert services.projects(ctx.actor, receipt_status="PARTIAL")["count"] == 0
    assert services.projects(ctx.actor, overdue_only=True)["count"] == 0


def test_summary_scope_is_independent_and_batches_require_acceptance_read(settings):
    ctx = create_settlement_context(settings)
    facts(ctx)
    grant_operation(ctx.person, "annotation.view_settlement_invoice", "all")
    with pytest.raises(PermissionDenied):
        services.project_settlement_summary(ctx.actor, ctx.project.pk)
    grant_operation(ctx.person, "annotation.view_settlement_summary", "self")
    summary = services.project_settlement_summary(ctx.actor, ctx.project.pk)
    assert summary["batches"] == []
    assert summary["acceptance_summary"] == "不可见"
    assert summary["invoiced_amount"] == 80
    detail = services.project_detail(ctx.actor, ctx.project.pk)
    assert detail["invoice_status"] == "PARTIAL"
    assert detail["can_view_settlement_invoice"] is True
    assert detail["can_view_settlement_receipt"] is False
    assert detail["can_view_settlement_receivable"] is False


@pytest.mark.parametrize(
    "first,second",
    [
        ("view_settlement_receipt", "view_settlement_receivable"),
        ("view_settlement_receivable", "view_settlement_receipt"),
    ],
)
def test_overdue_amount_requires_all_three_reads_in_every_project_projection(
    settings, first, second
):
    ctx = create_settlement_context(settings)
    _, due, _, _ = facts(ctx)
    due.due_date = timezone.localdate() - timedelta(days=1)
    due.save(update_fields=["due_date"])
    grant_operation(ctx.person, "annotation.view_acceptance", "self")
    summary_grant = grant_operation(ctx.person, "annotation.view_settlement_summary", "self")

    def overdue_values():
        summary = services.project_settlement_summary(ctx.actor, ctx.project.pk)
        assert len(summary["batches"]) == 1
        return (
            services.project_detail(ctx.actor, ctx.project.pk)["overdue_amount"],
            services.projects(ctx.actor)["items"][0]["overdue_amount"],
            summary["overdue_amount"],
            summary["batches"][0]["overdue_amount"],
        )

    assert overdue_values() == (None, None, None, None)
    grant_operation(ctx.person, "annotation." + first, "self")
    assert overdue_values() == (None, None, None, None)
    grant_operation(ctx.person, "annotation." + second, "self")
    assert tuple(Decimal(value) for value in overdue_values()) == (Decimal("70.00"),) * 4
    summary_grant.delete()
    assert services.project_detail(ctx.actor, ctx.project.pk)["overdue_amount"] is None
    assert services.projects(ctx.actor)["items"][0]["overdue_amount"] is None
    assert services.projects(ctx.actor, overdue_only=True)["count"] == 0
    with pytest.raises(PermissionDenied):
        services.project_settlement_summary(ctx.actor, ctx.project.pk)


def test_overview_public_identity_has_no_private_acceptance_or_financial_search(settings):
    ctx = create_settlement_context(settings)
    ctx.batch.title = "private-acceptance-marker"
    ctx.batch.evidence_url = "https://example.com/private-evidence-marker"
    ctx.batch.save(update_fields=["title", "evidence_url"])
    facts(ctx)
    result = services.project_overview(ctx.actor, limit=1)
    assert result["count"] == 1
    assert result["items"][0]["project_type"] == "ORDINARY"
    assert set(result["items"][0]) == {
        "project_type",
        "project_id",
        "application_id",
        "project_code",
        "project_name",
        "customer_name",
        "pm_name",
        "status",
        "kind",
        "row_key",
    }
    assert services.project_overview(ctx.actor, search="private-acceptance-marker")["count"] == 0
    assert services.project_overview(ctx.actor, search="private-evidence-marker")["count"] == 0
    assert services.project_overview_summary(ctx.actor)["projects"] == 1


def test_financial_history_is_exact_read_and_trusted_type_only(settings):
    ctx = history_context(settings)
    invoice, due, receipt, allocation = facts(ctx)
    for action, row in [
        ("settlement.invoice_created", invoice),
        ("settlement.receipt_created", receipt),
    ]:
        record_business_operation(
            actor=ctx.actor,
            action=action,
            object_type="project",
            object_id=ctx.project.pk,
            after={"record_type": type(row).__name__, "record_id": row.pk},
            reason="financial-secret",
        )
    # Legacy records with absent or contradictory types fail closed even with a read grant.
    for kind in [None, "Unknown", "SettlementReceipt", [], {}, 1]:
        record_business_operation(
            actor=ctx.actor,
            action="settlement.invoice_created",
            object_type="project",
            object_id=ctx.project.pk,
            after={} if kind is None else {"record_type": kind, "record_id": invoice.pk},
            reason="untrusted-secret",
        )
    history = services.project_history(ctx.actor, ctx.project.pk)
    assert history["application"] is None
    assert history["operations"] == []
    grant_operation(ctx.person, "annotation.view_settlement_invoice", "self")
    operations = services.project_history(ctx.actor, ctx.project.pk)["operations"]
    assert [row.action for row in operations] == ["settlement.invoice_created"]
    assert operations[0].after["record_type"] == "SettlementInvoice"
    assert services.project_history(ctx.actor, ctx.project.pk)["application"] is None


def test_final_rejection_history_exposes_state_but_not_acceptance_reason(settings):
    from modules.annotation.models import ProjectStatusHistory
    from modules.audit.models import BusinessOperation

    ctx = history_context(settings)
    BusinessOperation.objects.create(
        actor=ctx.actor,
        action="project.delivery",
        object_type="project",
        object_id=ctx.project.pk,
        before={"status": "ACCEPTING"},
        after={
            "status": "OPERATING",
            "evidence": {"trigger": "final_acceptance_rejected"},
        },
        reason="private-rejection",
    )
    ProjectStatusHistory.objects.create(
        project=ctx.project,
        from_status="ACCEPTING",
        to_status="OPERATING",
        reason="private-rejection",
        changed_by_id=ctx.actor.pk,
    )
    grant_operation(ctx.person, "annotation.view_acceptance", "self")
    history = services.project_history(ctx.actor, ctx.project.pk)
    assert history["statuses"][0].to_status == "OPERATING"
    assert history["statuses"][0].reason == ""
    assert history["statuses"][0].changed_by_id is None
    assert history["operations"] == []
    assert "private-rejection" not in str(
        [(r.before, r.after, r.reason) for r in history["operations"]]
    )
    grant_operation(ctx.person, "annotation.view_acceptance_history", "self")
    assert (
        services.project_history(ctx.actor, ctx.project.pk)["statuses"][0].reason
        == "private-rejection"
    )


@pytest.mark.parametrize(
    "operation,read",
    [
        ("edit_acceptance", "view_acceptance"),
        ("approve_acceptance", "view_acceptance"),
        ("view_acceptance_history", "view_acceptance"),
        ("create_settlement_invoice", "view_settlement_invoice"),
        ("reverse_settlement_allocation", "view_settlement_receipt"),
    ],
)
def test_functional_capabilities_use_required_read_intersections(settings, operation, read):
    ctx = create_settlement_context(settings)
    grant_finance(ctx.person, "invoice", "receipt", "cash")
    grant_operation(ctx.person, "annotation." + operation, "self")
    assert services.capabilities(ctx.actor)["operations"]["annotation." + operation] is False
    grant_operation(ctx.person, "annotation." + read, "all")
    assert services.capabilities(ctx.actor)["operations"]["annotation." + operation] is True
    grant_operation(ctx.person, "annotation." + read, "self", effect="deny")
    assert services.capabilities(ctx.actor)["operations"]["annotation." + operation] is False


def test_summary_batches_require_history_for_revisions(settings):
    from django.utils import timezone

    from modules.integration.models import FileObject

    ctx = create_settlement_context(settings)
    grant_operation(ctx.person, "annotation.view_acceptance", "self")
    grant_operation(ctx.person, "annotation.submit_acceptance", "self")
    grant_operation(ctx.person, "annotation.view_settlement_summary", "self")
    evidence = FileObject.objects.create(
        project=ctx.project,
        uploader=ctx.actor,
        purpose="EVIDENCE",
        status="READY",
        storage_key="test/summary-rev.png",
        original_name="proof.png",
        content_type="image/png",
        size=1,
        checksum="0" * 64,
    )
    ctx.batch.workflow_version = 2
    ctx.batch.tax_basis = "EXCLUSIVE"
    ctx.batch.period_start = timezone.localdate()
    ctx.batch.period_end = timezone.localdate()
    ctx.batch.quantity_description = "100"
    ctx.batch.evidence_file = evidence
    ctx.batch.material_url = "https://example.com/private-material"
    ctx.batch.save(
        update_fields=[
            "workflow_version",
            "tax_basis",
            "period_start",
            "period_end",
            "quantity_description",
            "evidence_file",
            "material_url",
        ]
    )
    services.acceptance_submit(ctx.actor, ctx.batch.pk, {"version": ctx.batch.version})
    summary = services.project_settlement_summary(ctx.actor, ctx.project.pk)
    assert summary["batches"][0]["revisions"] == []
    grant_operation(ctx.person, "annotation.view_acceptance_history", "self")
    assert (
        len(
            services.project_settlement_summary(ctx.actor, ctx.project.pk)["batches"][0][
                "revisions"
            ]
        )
        == 1
    )


def test_financial_and_acceptance_filters_scope_before_count_and_page(settings):
    ctx = create_settlement_context(settings)
    ctx.batch.status = "SUBMITTED"
    ctx.batch.save(update_fields=["status"])
    facts(ctx)
    ctx.project.pm = ctx.other_person
    ctx.project.save(update_fields=["pm"])
    for code in ["view_acceptance", "view_settlement_summary"]:
        grant_operation(ctx.person, "annotation." + code, "self")
    assert services.projects(ctx.actor, pending_acceptance=True, limit=1)["count"] == 0
    assert services.projects(ctx.actor, invoice_status="PARTIAL", limit=1)["count"] == 0


def test_legacy_capabilities_represent_legitimate_services_and_required_intersections(settings):
    ctx = create_settlement_context(settings)
    BusinessPermissionCutover.objects.filter(pk=1).update(mode="LEGACY")
    grant_operation(ctx.person, "annotation.change_project", "self")
    operations = services.capabilities(ctx.actor)["operations"]
    assert operations["annotation.view_acceptance"] is True
    assert operations["annotation.pause_project_execution"] is True
    assert operations["annotation.create_acceptance"] is True
    assert "annotation.establish_project" not in operations
    assert operations["annotation.view_settlement_invoice"] is False
    assert operations["annotation.create_settlement_receipt"] is False
    # All read and self write must intersect functionally without upgrading write scope.
    grant_operation(ctx.person, "annotation.view_settlement", "all")
    grant_operation(ctx.person, "annotation.record_receipt", "all")
    operations = services.capabilities(ctx.actor)["operations"]
    assert operations["annotation.view_settlement_invoice"] is True
    assert operations["annotation.create_settlement_receipt"] is True
    assert operations["annotation.create_settlement_invoice"] is False
    grant_operation(ctx.person, "annotation.view_project", "self", effect="deny")
    operations = services.capabilities(ctx.actor)["operations"]
    assert operations["annotation.pause_project_execution"] is False
    assert operations["annotation.create_acceptance"] is False
    assert operations["annotation.view_acceptance"] is True
