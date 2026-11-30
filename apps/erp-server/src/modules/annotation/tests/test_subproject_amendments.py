"""Post-initiation revisions use real child approvals, scopes and financial facts."""

from copy import deepcopy
from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.utils import timezone
from ninja.errors import HttpError
from tests.granular_helpers import grant_operation
from tests.legacy_cash_helpers import seed_allocation, seed_receipt, seed_reversed_allocation
from tests.legacy_invoice_helpers import seed_invoice
from tests.test_finance_1030_cash import default_cash_account
from tests.test_quotation_adjustments import invoice_data
from tests.test_settlements import reverse_payload

from modules.annotation import services
from modules.annotation.models import (
    AcceptanceBatch,
    AcceptanceEvent,
    Project,
    ProjectInitiationRequest,
    ProjectQuote,
    QuotationAmendment,
    SubprojectApprovalEvent,
)
from modules.annotation.models.billing_requests import AcceptanceBillingRequest
from modules.annotation.models.settlement import SettlementInvoice, SettlementReceipt
from modules.approval import services as approval_services
from modules.approval.models import ApprovalTask

from . import test_subproject_applications as foundation_tests
from . import test_subproject_reviews as review_tests

subproject_fixture = foundation_tests.subproject_fixture
review_fixture = review_tests.review_fixture

pytestmark = pytest.mark.django_db


def authorize(actor, person, *codes, scope="self"):
    actor.user_permissions.add(
        *Permission.objects.filter(content_type__app_label="annotation", codename__in=codes)
    )
    for code in codes:
        grant_operation(person, "annotation." + code, scope)


def child(f):
    application = f.approve(f.submit())
    return (
        Project.objects.get(pk=application["project_id"]),
        ProjectQuote.objects.get(pk=application["confirmed_quote_id"]),
        ProjectInitiationRequest.objects.get(pk=application["id"]),
    )


def payload(quote, **extra):
    return {
        "version": quote.version,
        "pricing_method": "计件",
        "unit_price": "3.500000",
        "reason": "客户确认子项目新价格",
        "history": [],
        **extra,
    }


def submit(actor, project, quote, *, direct=False, **extra):
    data = payload(quote, **extra)
    preview = services.quotation_amendment_preview(actor, project.pk, data)
    command = {
        **data,
        "preview_fingerprint": preview["fingerprint"],
        "idempotency_key": str(uuid4()),
        "direct": direct,
    }
    return services.quotation_amendment_submit(actor, project.pk, command), command


def test_pm_revision_needs_other_reviewer_and_preserves_original_approval(review_fixture):
    f = review_fixture
    project, quote, application = child(f)
    original = deepcopy((application.quotation, application.snapshot, application.details))
    event = SubprojectApprovalEvent.objects.get(application=application)
    original_event = deepcopy(event.snapshot)
    initial_task = ApprovalTask.objects.get(instance__approval_type="PROJECT_INITIATION")
    original_task = deepcopy(initial_task.details)
    parent_before = (f.parent.project_name, f.parent.version, f.parent.status)
    authorize(
        f.creator,
        f.person,
        "view_project",
        "view_quotation",
        "request_quotation_amendment",
        "review_quotation_amendment",
    )
    result, _ = submit(f.creator, project, quote)
    assert result["status"] == "SUBMITTED"
    quote.refresh_from_db()
    assert quote.unit_price == Decimal("2.125000")
    decision = {"version": result["version"], "decision": "APPROVE", "reason": "同意改价"}
    with pytest.raises(PermissionDenied):
        services.quotation_amendment_review(f.creator, result["id"], decision)
    task = ApprovalTask.objects.get(instance__approval_type="PROJECT_QUOTATION_AMENDMENT")
    assert approval_services.todo_detail(f.reviewer, task.pk)["amendment"]["id"] == result["id"]
    applied = services.quotation_amendment_review(f.reviewer, result["id"], decision)
    assert applied["status"] == "APPLIED"
    quote.refresh_from_db()
    assert (quote.unit_price, quote.version, quote.source, quote.source_application_id) == (
        Decimal("3.500000"),
        2,
        "SUBPROJECT",
        application.pk,
    )
    application.refresh_from_db()
    event.refresh_from_db()
    initial_task.refresh_from_db()
    assert (application.quotation, application.snapshot, application.details) == original
    assert event.snapshot == original_event and initial_task.details == original_task
    f.parent.refresh_from_db()
    assert (f.parent.project_name, f.parent.version, f.parent.status) == parent_before
    assert not ProjectQuote.objects.filter(project=f.parent).exists()
    later = services.acceptance_create(
        f.reviewer,
        {
            "project_id": project.pk,
            "title": "新报价后验收",
            "amount": "21.00",
            "idempotency_key": "child-after-quote",
        },
    )
    assert later["source"]["unit_price"] == "3.500000"


def test_direct_revision_requires_exact_permission_and_replays_once(review_fixture):
    f = review_fixture
    project, quote, _ = child(f)
    f.reviewer.is_superuser = False
    f.reviewer.save(update_fields=["is_superuser"])
    authorize(f.reviewer, f.reviewer_person, "view_project", "view_quotation", scope="all")
    with pytest.raises(PermissionDenied):
        services.quotation_amendment_preview(f.reviewer, project.pk, payload(quote))
    authorize(f.reviewer, f.reviewer_person, "request_quotation_amendment", scope="all")
    preview = services.quotation_amendment_preview(f.reviewer, project.pk, payload(quote))
    command = {
        **payload(quote),
        "preview_fingerprint": preview["fingerprint"],
        "idempotency_key": "child-direct",
        "direct": True,
    }
    with pytest.raises(PermissionDenied):
        services.quotation_amendment_submit(f.reviewer, project.pk, command)
    authorize(f.reviewer, f.reviewer_person, "apply_quotation_amendment", scope="all")
    result = services.quotation_amendment_submit(f.reviewer, project.pk, command)
    assert result["status"] == "APPLIED"
    assert services.quotation_amendment_submit(f.reviewer, project.pk, command) == result
    assert not ApprovalTask.objects.filter(
        instance__approval_type="PROJECT_QUOTATION_AMENDMENT"
    ).exists()
    assert quote.events.filter(action="AMEND", actor=f.reviewer).count() == 1
    assert QuotationAmendment.objects.get().reason == "客户确认子项目新价格"


def test_parent_pm_cannot_revise_someone_elses_child(review_fixture):
    f = review_fixture
    project, quote, _ = child(f)
    authorize(
        f.other, f.other_person, "view_project", "view_quotation", "request_quotation_amendment"
    )
    with pytest.raises((PermissionDenied, Http404)):
        services.quotation_amendment_preview(f.other, project.pk, payload(quote))
    assert not QuotationAmendment.objects.exists()


def test_revision_does_not_propagate_to_another_child_or_parent(review_fixture):
    f = review_fixture
    project, quote, _ = child(f)
    sibling_draft = f.save(
        project_name="独立报价的另一个子项目",
        quotation={"pricing_method": "计件", "unit_price": "1.250000"},
        idempotency_key="sibling-draft",
    )
    sibling = f.approve(f.submit(sibling_draft))
    submit(f.reviewer, project, quote, direct=True)
    sibling_quote = ProjectQuote.objects.get(project_id=sibling["project_id"])
    assert sibling_quote.unit_price == Decimal("1.250000") and sibling_quote.version == 1
    f.parent.refresh_from_db()
    assert f.parent.status == "OPERATING" and f.parent.version == 1
    assert not ProjectQuote.objects.filter(project=f.parent).exists()


def test_child_cannot_revise_a_quote_pointing_to_another_application(review_fixture):
    f = review_fixture
    project, quote, application = child(f)
    other = f.save(project_name="其他立项草稿", idempotency_key="other-application")
    ProjectQuote.objects.filter(pk=quote.pk).update(source_application_id=other["id"])
    with pytest.raises(HttpError) as error:
        services.quotation_amendment_preview(f.reviewer, project.pk, payload(quote))
    assert error.value.status_code == 409
    application.refresh_from_db()
    assert application.status == "APPROVED"
    assert not QuotationAmendment.objects.exists()


def test_child_quote_capabilities_do_not_query_each_original_application(review_fixture):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    f = review_fixture
    child(f)
    with CaptureQueriesContext(connection) as queries:
        assert services.quotations(f.reviewer)["count"] == 1
    baseline = len(queries)
    for number in range(8):
        draft = f.save(
            project_name=f"子项目报价列表-{number}",
            quotation={"pricing_method": "计件", "unit_price": "1.250000"},
            idempotency_key=f"child-quote-list-{number}",
        )
        f.approve(f.submit(draft))
    with CaptureQueriesContext(connection) as queries:
        page = services.quotations(f.reviewer)
    assert page["count"] == 9
    assert all(row["capabilities"]["can_apply_amendment"] for row in page["items"])
    assert len(queries) <= baseline + 2, (baseline, len(queries))


@pytest.mark.parametrize("status", ["CLOSED", "VOIDED"])
def test_terminal_child_cannot_be_repriced(review_fixture, status):
    f = review_fixture
    project, quote, _ = child(f)
    project.status = status
    project.save(update_fields=["status"])
    with pytest.raises(HttpError) as error:
        services.quotation_amendment_preview(f.reviewer, project.pk, payload(quote))
    assert error.value.status_code == 409
    context = services.quotation_context(f.reviewer, project.pk)
    assert not context["capabilities"]["can_apply_amendment"]


def test_child_revision_requires_matching_approved_source_application(review_fixture):
    f = review_fixture
    project, quote, application = child(f)
    application.status = "RETURNED"
    application.save(update_fields=["status"])
    with pytest.raises(HttpError) as error:
        services.quotation_amendment_preview(f.reviewer, project.pk, payload(quote))
    assert error.value.status_code == 409
    assert not services.quotation_context(f.reviewer, project.pk)["capabilities"][
        "can_apply_amendment"
    ]


def test_pending_and_stale_child_revisions_cannot_overwrite_each_other(review_fixture):
    f = review_fixture
    project, quote, _ = child(f)
    f.amendment_policy()
    row, _ = submit(f.reviewer, project, quote)
    with pytest.raises(HttpError) as error:
        submit(f.reviewer, project, quote, direct=True)
    assert error.value.status_code == 409
    services.quotation_amendment_withdraw(
        f.reviewer, row["id"], {"version": row["version"], "reason": "重新报价"}
    )
    f.amendment_policy(mode="AUTHORIZED_BYPASS", version=1)
    preview = services.quotation_amendment_preview(f.reviewer, project.pk, payload(quote))
    submit(f.reviewer, project, quote, direct=True)
    with pytest.raises(HttpError) as error:
        services.quotation_amendment_submit(
            f.reviewer,
            project.pk,
            {
                **payload(quote),
                "preview_fingerprint": preview["fingerprint"],
                "idempotency_key": "outdated-child",
                "direct": True,
            },
        )
    assert error.value.status_code == 409
    assert QuotationAmendment.objects.filter(status="APPLIED").count() == 1


def test_child_history_changes_need_separate_permission_and_leave_unselected_batches(
    review_fixture,
):
    f = review_fixture
    project, quote, _ = child(f)
    selected = services.acceptance_create(
        f.reviewer,
        {
            "project_id": project.pk,
            "title": "调整批次",
            "amount": "100.00",
            "idempotency_key": "child-selected",
        },
    )
    other = services.acceptance_create(
        f.reviewer,
        {
            "project_id": project.pk,
            "title": "保留批次",
            "amount": "200.00",
            "idempotency_key": "child-other",
        },
    )
    f.reviewer.is_superuser = False
    f.reviewer.save(update_fields=["is_superuser"])
    authorize(
        f.reviewer,
        f.reviewer_person,
        "view_project",
        "view_quotation",
        "apply_quotation_amendment",
        scope="all",
    )
    history = [{"batch_id": selected["acceptance_id"], "target_amount": "80.00"}]
    with pytest.raises(PermissionDenied):
        submit(f.reviewer, project, quote, direct=True, history=history)
    authorize(f.reviewer, f.reviewer_person, "adjust_quotation_history", scope="all")
    submit(f.reviewer, project, quote, direct=True, history=history)
    assert AcceptanceBatch.objects.get(pk=selected["acceptance_id"]).amount == Decimal("80.00")
    assert AcceptanceBatch.objects.get(pk=other["acceptance_id"]).amount == Decimal("200.00")


def test_child_paid_history_keeps_invoice_receipt_and_requires_real_difference_resolution(
    review_fixture,
    settings,
    tmp_path,
):
    f = review_fixture
    project, quote, application = child(f)
    actor = f.reviewer
    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
    settings.MEDIA_ROOT = tmp_path
    project.test_invoice_actor = actor
    project.test_invoice_files = {}
    customer = project.customer
    customer.customer_full_name = customer.customer_full_name or "合成客户有限公司"
    customer.taxpayer_id = customer.taxpayer_id or "SYNTHETIC-TAX"
    customer.save(update_fields=["customer_full_name", "taxpayer_id"])
    batch = AcceptanceBatch.objects.create(
        project=project,
        sequence=1,
        title="原已验收批次",
        delivery_scope="全量",
        amount="100.00",
        workflow_version=2,
        status="ACCEPTED",
        recorded_by=actor,
    )
    event = AcceptanceEvent.objects.create(
        batch=batch,
        action="APPROVE",
        after={"amount": "100.00"},
        recorded_by=actor,
    )
    billing = AcceptanceBillingRequest.objects.create(
        batch=batch,
        project=project,
        customer=project.customer,
        pm=project.pm,
        project_code=project.project_code,
        project_name=project.project_name,
        customer_name=project.customer.customer_name,
        customer_full_name=customer.customer_full_name,
        taxpayer_id=customer.taxpayer_id,
        pm_name=project.pm.name,
        acceptance_no="2610160001",
        amount="100.00",
        approved_at=timezone.now(),
        source_event=event,
        created_by=actor,
    )
    # Historical invoice fact: the direct registration entry is retired (e99c09ce).
    invoice = seed_invoice(actor, invoice_data(project, batch, "100.00", "old"))
    receipt = seed_receipt(
        actor,
        {
            "project_id": project.pk,
            "received_on": date.today(),
            "amount": "100.00",
            "reference": "CHILD-BANK",
            "evidence_url": "https://example.com/child-bank",
            "idempotency_key": "child-cash",
            "allocations": [
                {"receivable_id": invoice["allocations"][0]["receivable_id"], "amount": "100.00"}
            ],
        },
    )
    submit(
        actor,
        project,
        quote,
        direct=True,
        history=[{"batch_id": batch.pk, "target_amount": "80.00"}],
    )
    difference = services.quotation_adjustments(actor, project.pk)["items"][0]
    assert (
        difference["target_amount"],
        difference["invoice_difference"],
        difference["receipt_difference"],
    ) == (
        Decimal("80.00"),
        Decimal("-20.00"),
        Decimal("-20.00"),
    )
    assert services.project_settlement_summary(actor, project.pk)["quotation_adjustment_pending"]
    billing.refresh_from_db()
    assert billing.amount == Decimal("100.00") and billing.current_target_amount == Decimal("80.00")
    event.refresh_from_db()
    assert event.after == {"amount": "100.00"}
    resolution = {
        "version": difference["version"],
        "method": "RECONCILE",
        "amount": "0.00",
        "reference": "child-reconcile",
        "evidence_url": "https://example.com/checked",
        "reason": "核对差额",
        "idempotency_key": "child-reconcile",
    }
    with pytest.raises(HttpError) as error:
        services.quotation_adjustment_resolve(actor, difference["id"], resolution)
    assert error.value.status_code == 409
    seed_reversed_allocation(actor, receipt["allocations"][0]["id"], reverse_payload())
    services.settlement_reverse_invoice(actor, invoice["id"], reverse_payload())
    replacement = seed_invoice(actor, invoice_data(project, batch, "80.00", "new"))
    receipt_row = SettlementReceipt.objects.get(pk=receipt["id"])
    seed_allocation(
        actor,
        receipt_row.pk,
        {
            "version": receipt_row.version,
            "allocations": [
                {"receivable_id": replacement["allocations"][0]["receivable_id"], "amount": "80.00"}
            ],
        },
    )
    refunded = services.quotation_adjustment_resolve(
        actor,
        difference["id"],
        {
            **resolution,
            "method": "REFUND",
            "amount": "20.00",
            "receipt_id": receipt["id"],
            "bank_account_id": default_cash_account().pk,
            "reference": "child-refund",
            "idempotency_key": "child-refund",
        },
    )
    resolved = services.quotation_adjustment_resolve(
        actor, difference["id"], {**resolution, "version": refunded["version"]}
    )
    assert resolved["status"] == "RESOLVED"
    assert SettlementInvoice.objects.get(pk=invoice["id"]).amount == Decimal("100.00")
    assert SettlementReceipt.objects.get(pk=receipt["id"]).amount == Decimal("100.00")
    application.refresh_from_db()
    assert application.quotation["unit_price"] == "2.125000"
