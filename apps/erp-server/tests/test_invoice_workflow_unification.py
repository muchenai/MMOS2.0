"""Invoice work remains complete across the application cutover."""

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from tests.test_acceptance_v2 import BASE as ACCEPTANCES
from tests.test_acceptance_v2 import action, post, setup_v2
from tests.test_billing_applications import BASE, accepted_pair, application_payload
from tests.test_project_review import _actor

from modules.annotation.models import AcceptanceBatch, AcceptanceBillingRequest, Project
from modules.annotation.models.settlement import InvoiceAllocation, SettlementInvoice
from modules.approval.models import ApprovalTask

pytestmark = pytest.mark.django_db
URL = "/api/v1/annotation-projects/finance/invoice-matters"


@pytest.fixture(autouse=True)
def configure(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


def matters(client, **query):
    response = client.get(URL, query)
    assert response.status_code == 200, response.content
    return response.json()


def test_finance_global_project_grants_cannot_approve_or_receive_review_todo():
    pmo, pm, _, row, _ = setup_v2()
    submitted = action(pm, row, "submit").json()
    finance = _actor(
        "INVOICE-ONLY",
        permissions=(
            "annotation.view_project",
            "annotation.change_project",
            "annotation.manage_all_projects",
            "annotation.view_settlement",
            "annotation.manage_settlement",
        ),
    )
    before = AcceptanceBatch.objects.get(pk=row["acceptance_id"]).version
    detail = finance.get(f"{ACCEPTANCES}/{row['acceptance_id']}").json()
    assert detail["can_review"] is False
    assert detail.get("review_todo_id") is None
    task = ApprovalTask.objects.get(instance__approval_type="PROJECT_ACCEPTANCE")
    assert action(finance, submitted, "review", approve=True).status_code == 403
    assert post(
        finance,
        f"/api/v1/approvals/todos/{task.pk}/review",
        {
            "version": submitted["version"],
            "decision": "APPROVE",
            "reason": "",
        },
    ).status_code in {403, 404}
    assert AcceptanceBatch.objects.get(pk=row["acceptance_id"]).version == before
    detail = pmo.get(f"{ACCEPTANCES}/{row['acceptance_id']}").json()
    assert detail["review_todo_id"] == task.pk
    assert (
        post(
            pmo,
            f"/api/v1/approvals/todos/{task.pk}/review",
            {
                "version": submitted["version"],
                "decision": "APPROVE",
                "reason": "",
            },
        ).status_code
        == 200
    )
    assert pmo.get(f"{ACCEPTANCES}/{row['acceptance_id']}").json()["review_todo_id"] is None


def test_historical_v1_acceptance_is_read_only_for_finance_and_pmo():
    from tests.test_staged_acceptance import seed_legacy_v1_batch

    pmo, _, _, batch = seed_legacy_v1_batch(status="SUBMITTED")
    finance = _actor(
        "OLD-INVOICE-ONLY",
        permissions=(
            "annotation.view_project",
            "annotation.change_project",
            "annotation.manage_all_projects",
            "annotation.view_settlement",
            "annotation.manage_settlement",
        ),
    )
    row = {"acceptance_id": batch.pk, "version": batch.version}
    detail = finance.get(f"{ACCEPTANCES}/{batch.pk}").json()
    assert detail["can_review"] is False
    assert pmo.get(f"{ACCEPTANCES}/{batch.pk}").json()["can_review"] is False
    assert action(finance, row, "review", approve=True).status_code == 409
    assert action(pmo, row, "review", approve=True).status_code == 409


def test_mixed_sources_are_filtered_and_paginated_after_reservation_deduplication():
    pmo, _, _, _, rows = accepted_pair()
    app = post(pmo, BASE, application_payload(rows[:1])).json()
    listing = matters(pmo, limit=1)
    assert listing["count"] == 2
    pages = listing["items"] + matters(pmo, offset=1, limit=1)["items"]
    assert {(r["source_type"], r["source_id"]) for r in pages} == {
        ("APPLICATION", app["id"]),
        ("REQUEST", AcceptanceBillingRequest.objects.get(batch_id=rows[1]["acceptance_id"]).pk),
    }
    assert len({r["key"] for r in pages}) == 2
    assert matters(pmo, status="PENDING")["count"] == 1
    assert matters(pmo, status="PROCESSING")["count"] == 1
    searched = matters(pmo, search=rows[1]["acceptance_no"], limit=1)
    assert searched["count"] == 1 and searched["items"][0]["source_type"] == "REQUEST"
    assert matters(pmo, project_id=rows[0]["project_id"])["count"] == 1


def test_feedback_preserves_acceptance_and_project_and_avoids_duplicate_work():
    pmo, _, _, _, rows = accepted_pair()
    app = post(pmo, BASE, application_payload(rows)).json()
    before = list(AcceptanceBatch.objects.values()), list(Project.objects.values())
    response = post(
        pmo,
        f"/api/v1/annotation-projects/finance/billing-applications/{app['id']}/return",
        {
            "version": app["version"],
            "reason": "购方资料不完整",
            "idempotency_key": "feedback",
        },
    )
    assert response.status_code == 200, response.content
    assert (list(AcceptanceBatch.objects.values()), list(Project.objects.values())) == before
    listing = matters(pmo)
    assert listing["count"] == 1
    assert listing["items"][0]["status"] == "NEEDS_INFO"
    assert listing["items"][0]["source_status"] == "RETURNED"
    replacement = post(pmo, BASE, application_payload(rows, "replacement")).json()
    active = matters(pmo, status="PENDING")
    assert active["count"] == 1 and active["items"][0]["source_id"] == replacement["id"]
    assert matters(pmo, status="NEEDS_INFO")["count"] == 0


def test_partial_legacy_request_is_processing_and_retains_canonical_detail():
    pmo, _, project, _, rows = accepted_pair()
    batch_id = rows[0]["acceptance_id"]
    actor = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    invoice = SettlementInvoice.objects.create(
        project=project,
        actor=actor,
        invoice_no="OLD-PARTIAL",
        amount="20.00",
        issued_on=timezone.localdate(),
        idempotency_key="old-partial",
        request_hash="fixture",
    )
    InvoiceAllocation.objects.create(invoice=invoice, batch_id=batch_id, amount="20.00")
    request = AcceptanceBillingRequest.objects.get(batch_id=batch_id)
    listing = matters(pmo, search=rows[0]["acceptance_no"], status="PROCESSING")
    assert listing["count"] == 1
    item = listing["items"][0]
    assert item["source_status"] == "PARTIAL"
    assert item["target_url"] == f"/invoices/requests/{request.pk}"
    detail = pmo.get(
        "/api/v1/annotation-projects/billing-requests", {"billing_request_id": request.pk}
    )
    assert detail.status_code == 200
    assert detail.json()["items"][0]["id"] == request.pk


def test_group_with_one_reserved_member_keeps_remaining_work():
    from tests.test_rev7_group_invoices import approved_group

    pmo, _, _, _, group, batches, _ = approved_group()
    rows = [{"acceptance_id": batch.pk, "version": batch.version} for batch in batches]
    created = post(pmo, BASE, application_payload(rows[:1]))
    assert created.status_code == 200, created.content
    listing = matters(pmo)
    assert listing["count"] == 2
    group_row = next(r for r in listing["items"] if r["source_type"] == "GROUP")
    assert group_row["target_url"] == f"/finance-groups/{group.pk}"
    assert [member["batch_id"] for member in group_row["members"]] == [batches[1].pk]
    assert {r["source_type"] for r in listing["items"]} == {"APPLICATION", "GROUP"}
    assert matters(pmo, project_id=batches[0].project_id)["count"] == 1


def test_zero_completion_is_completed_without_creating_invoice():
    pmo, pm, _, row, _ = setup_v2(amount="0.00")
    submitted = action(pm, row, "submit").json()
    reviewed = action(pmo, submitted, "review", approve=True).json()
    app = post(pmo, BASE, application_payload([reviewed])).json()
    completed = post(
        pmo,
        f"/api/v1/annotation-projects/finance/billing-applications/{app['id']}/complete-zero",
        {
            "version": app["version"],
            "reason": "无需开票",
            "idempotency_key": "zero-complete",
        },
    )
    assert completed.status_code == 200, completed.content
    listing = matters(pmo, status="COMPLETED")
    assert listing["count"] == 1
    assert listing["items"][0]["source_status"] == "COMPLETED_ZERO"
    assert not SettlementInvoice.objects.exists()


def test_granular_finance_read_does_not_grant_acceptance_review(settings):
    from django.core.exceptions import PermissionDenied

    from finance_test_helpers import grant_finance
    from granular_helpers import grant_operation
    from granular_settlement_helpers import create_settlement_context
    from modules.annotation import services

    ctx = create_settlement_context(settings, suffix="invoice-review-scope")
    ctx.project.commercial_workflow_version = 2
    ctx.project.save(update_fields=["commercial_workflow_version"])
    ctx.batch.workflow_version = 2
    ctx.batch.status = "SUBMITTED"
    ctx.batch.submitted_by = ctx.other
    ctx.batch.save(update_fields=["workflow_version", "status", "submitted_by"])
    grant_operation(ctx.person, "annotation.view_acceptance")
    grant_operation(ctx.person, "annotation.view_settlement_invoice")
    grant_operation(ctx.person, "annotation.create_settlement_invoice")
    grant_finance(ctx.person, "invoice")
    assert not services.acceptance_task_scope(ctx.actor, review=True).exists()
    with pytest.raises(PermissionDenied):
        services.acceptance_review_v2(
            ctx.actor, ctx.batch.pk, {"version": ctx.batch.version, "approve": True}
        )


def test_hidden_finance_fields_cannot_be_searched_filtered_or_leaked(settings):
    from django.core.exceptions import PermissionDenied

    from finance_test_helpers import grant_finance
    from granular_helpers import grant_operation
    from granular_settlement_helpers import create_settlement_context
    from modules.annotation import services

    ctx = create_settlement_context(settings, suffix="invoice-matter-fields")
    grant_operation(ctx.person, "annotation.view_settlement_invoice")
    grant_finance(ctx.person, "invoice")
    grant_operation(ctx.person, "iam.fin_invoice_project_name_view", effect="deny")
    grant_operation(ctx.person, "iam.fin_invoice_status_view", effect="deny")
    from modules.annotation.models.acceptance import AcceptanceEvent

    event = AcceptanceEvent.objects.create(
        batch=ctx.batch, action="APPROVE", before={}, after={}, recorded_by=ctx.actor
    )
    AcceptanceBillingRequest.objects.create(
        batch=ctx.batch,
        project=ctx.project,
        customer=ctx.project.customer,
        pm=ctx.person,
        project_code=ctx.project.project_code,
        project_name=ctx.project.project_name,
        customer_name="秘密客户",
        amount="100.00",
        approved_at=timezone.now(),
        created_by=ctx.actor,
        source_event=event,
    )
    listing = services.invoice_matters(ctx.actor)
    assert listing["count"] == 1
    item = listing["items"][0]
    assert item["members"][0]["project_name"] is None
    assert item["status"] is None and item["source_status"] is None
    assert item["target_url"] is None
    with pytest.raises(PermissionDenied):
        services.invoice_matters(ctx.actor, search="秘密")
    with pytest.raises(PermissionDenied):
        services.invoice_matters(ctx.actor, status="PENDING")


def test_split_resubmission_keeps_only_unreplaced_feedback_members():
    pmo, _, _, _, rows = accepted_pair()
    app = post(pmo, BASE, application_payload(rows)).json()
    response = post(
        pmo,
        f"/api/v1/annotation-projects/finance/billing-applications/{app['id']}/return",
        {
            "version": app["version"],
            "reason": "分开安排",
            "idempotency_key": "split-feedback",
        },
    )
    assert response.status_code == 200
    assert post(pmo, BASE, application_payload(rows[:1], "split-new")).status_code == 200
    listing = matters(pmo)
    assert listing["count"] == 2
    returned = next(item for item in listing["items"] if item["status"] == "NEEDS_INFO")
    assert [member["batch_id"] for member in returned["members"]] == [rows[1]["acceptance_id"]]
    assert float(returned["total_amount"]) == float(rows[1]["amount"])
    assert matters(pmo, search=rows[0]["acceptance_no"], status="NEEDS_INFO")["count"] == 0
    assert matters(pmo, project_id=rows[0]["project_id"], status="NEEDS_INFO")["count"] == 0


@pytest.mark.parametrize(
    "target,expected_state", [("200.00", "PARTIAL"), ("80.00", "ADJUSTMENT_PENDING")]
)
def test_completed_application_does_not_hide_later_target_change(target, expected_state):
    from modules.annotation.models import BillingApplication

    pmo, _, project, _, rows = accepted_pair()
    app = post(pmo, BASE, application_payload(rows[:1])).json()
    actor = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    invoice = SettlementInvoice.objects.create(
        project=project,
        actor=actor,
        invoice_no="OLD-COMPLETE",
        amount=rows[0]["amount"],
        issued_on=timezone.localdate(),
        idempotency_key="old-complete",
        request_hash="fixture",
    )
    InvoiceAllocation.objects.create(
        invoice=invoice, batch_id=rows[0]["acceptance_id"], amount=rows[0]["amount"]
    )
    BillingApplication.objects.filter(pk=app["id"]).update(status="INVOICED")
    AcceptanceBillingRequest.objects.filter(batch_id=rows[0]["acceptance_id"]).update(
        status="COMPLETED", current_target_amount=target
    )
    listing = matters(pmo, search=rows[0]["acceptance_no"], status="PROCESSING")
    assert listing["count"] == 1
    assert listing["items"][0]["source_type"] == "REQUEST"
    assert listing["items"][0]["source_status"] == expected_state


def test_project_reader_sees_unified_applications_without_finance_workspace():
    from granular_helpers import activate_granular_permissions, grant_operation

    pmo, pm, project, other, rows = accepted_pair()
    app = post(pmo, BASE, application_payload(rows)).json()
    activate_granular_permissions()
    grant_operation(project.pm, "annotation.view_project", "self")
    grant_operation(project.pm, "annotation.view_settlement_invoice", "self")
    url = f"/api/v1/annotation-projects/projects/{project.pk}/invoice-matters"
    response = pm.get(url)
    assert response.status_code == 200, response.content
    listing = response.json()
    assert listing["count"] == 1
    assert (
        listing["items"][0]["target_url"]
        == f"/projects/{project.pk}/finance/applications/{app['id']}"
    )
    detail_url = (
        f"/api/v1/annotation-projects/projects/{project.pk}/billing-applications/{app['id']}"
    )
    response = pm.get(detail_url)
    assert response.status_code == 200, response.content
    detail = response.json()
    assert len(detail["members"]) == 2 and detail["total_amount"] == app["total_amount"]
    assert not any(
        detail[key]
        for key in ("can_return", "can_cancel", "can_create_invoice", "can_complete_zero")
    )
    assert detail["members"][0]["taxpayer_id"] is None
    assert detail["members"][0]["target_amount"] == app["members"][0]["target_amount"]
    assert pm.get(URL).status_code == 403
    from modules.hr.models import Person

    other.pm = Person.objects.create(name="另一经理", employee_no="MATTER-OTHER")
    other.save(update_fields=["pm"])
    assert pm.get(url).json()["count"] == 0
    assert pm.get(detail_url).status_code in {403, 404}


def test_historical_group_with_failed_handoff_is_not_lost():
    from tests.test_rev7_group_invoices import approved_group

    from modules.annotation.models import AcceptanceGroupHandoff

    pmo, _, _, _, group, batches, _ = approved_group()
    AcceptanceBillingRequest.objects.filter(batch__in=batches).delete()
    AcceptanceGroupHandoff.objects.filter(group=group).update(status="FAILED")
    listing = matters(pmo, status="PROCESSING")
    assert listing["count"] == 1
    row = listing["items"][0]
    assert row["source_status"] == "HANDOFF_PENDING"
    assert {member["batch_id"] for member in row["members"]} == {batch.pk for batch in batches}
    assert row["target_url"] == f"/finance-groups/{group.pk}"


def test_stale_application_is_needs_info_before_pagination():
    from decimal import Decimal

    pmo, _, _, _, rows = accepted_pair()
    assert post(pmo, BASE, application_payload(rows)).status_code == 200
    # Buyer facts are confirmed by finance (9345e480) and no longer stale the
    # instruction; a changed acceptance target still does.
    AcceptanceBillingRequest.objects.filter(batch_id=rows[0]["acceptance_id"]).update(
        current_target_amount=Decimal(rows[0]["amount"]) + Decimal("10.00")
    )
    listing = matters(pmo, status="NEEDS_INFO", limit=1)
    assert listing["count"] == 1
    assert listing["items"][0]["source_status"] == "NEEDS_RECONFIRMATION"
    assert matters(pmo, status="PENDING")["count"] == 0


def test_historical_volume_does_not_expand_page_queries(record_property):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext
    from tests.test_acceptance_read_performance import clone_batch

    from modules.annotation import services

    pmo, _, _, _, rows = accepted_pair()
    actor = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    batch = AcceptanceBatch.objects.get(pk=rows[0]["acceptance_id"])
    request = AcceptanceBillingRequest.objects.get(batch=batch)
    with CaptureQueriesContext(connection) as queries:
        assert services.invoice_matters(actor, limit=1)["count"] == 2
    baseline = len(queries)
    record_property("sql_seconds_two", sum(float(query["time"]) for query in queries))
    for sequence in range(3, 43):
        cloned = clone_batch(batch, sequence)
        request.pk = None
        request.batch = cloned
        request.acceptance_no = cloned.acceptance_no
        request.save()
    with CaptureQueriesContext(connection) as queries:
        result = services.invoice_matters(actor, offset=39, limit=1)
    assert result["count"] == 42 and len(result["items"]) == 1
    record_property("queries_two", baseline)
    record_property("queries_forty_two", len(queries))
    record_property("sql_seconds_forty_two", sum(float(query["time"]) for query in queries))
    assert len(queries) <= baseline + 2


@pytest.mark.parametrize(
    "field,query", [("amount", {"status": "PENDING"}), ("project_name", {"search": "同客户"})]
)
def test_anchor_project_cannot_authorize_filters_on_other_member_fields(field, query):
    from django.core.exceptions import PermissionDenied

    from finance_test_helpers import grant_finance
    from granular_helpers import activate_granular_permissions, grant_operation
    from modules.annotation import services
    from modules.hr.models import Person
    from modules.iam.models import PermissionScope

    pmo, pm, project, other, rows = accepted_pair()
    assert post(pmo, BASE, application_payload(rows)).status_code == 200
    other.pm = Person.objects.create(name="范围内另一PM", employee_no="FILTER-OTHER")
    other.save(update_fields=["pm"])
    activate_granular_permissions()
    grant_operation(project.pm, "annotation.view_project", "all")
    grant_operation(project.pm, "annotation.view_settlement_invoice", "all")
    grant_finance(project.pm, "invoice")
    PermissionScope.objects.filter(
        person=project.pm, permission__codename=f"fin_invoice_{field}_view"
    ).update(scope="self")
    actor = get_user_model().objects.get(pk=pm.session["_auth_user_id"])
    with pytest.raises(PermissionDenied):
        services.invoice_matters(actor, project_id=project.pk, **query)


def test_group_completed_member_and_pending_member_is_partial():
    from tests.test_rev7_group_invoices import approved_group

    pmo, _, project, _, _, batches, _ = approved_group()
    actor = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    invoice = SettlementInvoice.objects.create(
        project=project,
        actor=actor,
        invoice_no="GROUP-PARTIAL",
        amount="100.00",
        issued_on=timezone.localdate(),
        idempotency_key="group-partial",
        request_hash="fixture",
    )
    InvoiceAllocation.objects.create(invoice=invoice, batch=batches[0], amount="100.00")
    AcceptanceBillingRequest.objects.filter(batch=batches[0]).update(status="COMPLETED")
    listing = matters(pmo, status="PROCESSING")
    assert listing["count"] == 1
    assert listing["items"][0]["source_status"] == "PARTIAL"
