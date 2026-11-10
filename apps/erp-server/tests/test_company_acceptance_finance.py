import pytest
from tests.test_acceptance_v2 import BASE, action, post, setup_v2

from modules.annotation.models import Project

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("corruption", ["missing", "snapshot", "project", "customer"])
def test_existing_billing_identity_must_be_coherent_before_retry_or_sync(corruption):
    from ninja.errors import HttpError
    from tests.test_acceptance_groups import GROUPS, ready_group

    from modules.annotation.models import AcceptanceApprovalGroup, AcceptanceBillingRequest
    from modules.annotation.use_cases.acceptance_group_handoff import materialize_group_handoff
    from modules.annotation.use_cases.company_finance_sync import _sync_billing

    pmo, _, _, other, _, _, data = ready_group()
    response = post(pmo, GROUPS + "/approve", data)
    assert response.status_code == 200, response.content
    group = AcceptanceApprovalGroup.objects.get(pk=response.json()["id"])
    request = (
        AcceptanceBillingRequest.objects.filter(batch__approval_group_member__group=group)
        .order_by("pk")
        .first()
    )
    request.customer_full_name = "保留原始购方"
    if corruption == "missing":
        request.company = None
        request.company_snapshot = {}
    elif corruption == "snapshot":
        request.company_snapshot = {
            **request.company_snapshot,
            "company_id": request.company_id + 10000,
        }
    elif corruption == "project":
        assert request.project_id != other.pk
        request.project = other
    else:
        from modules.annotation.models import Customer

        request.customer = Customer.objects.create(
            customer_code="OTHER", customer_name="不相关客户"
        )
    request.save()
    with pytest.raises(HttpError, match="核对|冲突"):
        materialize_group_handoff(group, group.handoff)
    if corruption != "missing":
        with pytest.raises(HttpError, match="核对|冲突"):
            _sync_billing(group.company, request.pk)
    request.refresh_from_db()
    assert request.customer_full_name == "保留原始购方"


@pytest.fixture(autouse=True)
def configure(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


@pytest.mark.parametrize("version", [1, 2, 7])
@pytest.mark.parametrize("final", [False, True])
def test_missing_company_blocks_every_creation(version, final):
    _, pm, project, _, payload = setup_v2()
    Project.objects.filter(pk=project.pk).update(
        company=None, commercial_workflow_version=min(version, 2), flow_revision=version
    )
    response = post(pm, BASE, {**payload, "is_final": final, "idempotency_key": "missing-company"})
    assert response.status_code == 409, response.content
    assert "主体" in response.json()["detail"]


@pytest.mark.parametrize("version", [1, 2])
def test_missing_company_blocks_submit(version):
    from tests.test_staged_acceptance import setup_batch

    _, pm, project, row, _ = setup_batch() if version == 1 else setup_v2()
    Project.objects.filter(pk=project.pk).update(company=None)
    response = action(pm, row, "submit")
    assert response.status_code == 409, response.content
    assert "主体" in response.json()["detail"]


def test_group_requires_same_company_even_with_same_customer():
    from tests.test_acceptance_groups import GROUPS, ready_group

    from modules.annotation.models import CustomerCompany

    pmo, _, project, other, _, second, data = ready_group()
    company = CustomerCompany.objects.create(
        customer=project.customer,
        company_code="SECOND",
        short_name="另",
        full_name="另一公司",
        taxpayer_id="SECOND-TAX",
    )
    Project.objects.filter(pk=other.pk).update(company=company)
    from modules.annotation.models import AcceptanceBatch
    from modules.annotation.use_cases.customer_companies import basic_company_snapshot

    AcceptanceBatch.objects.filter(pk=second["acceptance_id"]).update(
        company=company, company_snapshot=basic_company_snapshot(company)
    )
    response = post(pmo, GROUPS + "/approve", data)
    assert response.status_code == 409, response.content
    assert "主体" in response.json()["detail"]


def test_same_company_mixed_group_freezes_basic_subject_and_handoff():
    from tests.test_acceptance_groups import GROUPS, ready_group

    from modules.annotation.models import AcceptanceApprovalGroup, AcceptanceBillingRequest

    pmo, pm, project, other, first, second, data = ready_group()
    project.company.status = "INACTIVE"
    project.company.save(update_fields=["status"])
    response = post(pmo, GROUPS + "/approve", data)
    assert response.status_code == 200, response.content
    group = AcceptanceApprovalGroup.objects.get(pk=response.json()["id"])
    assert group.company_id == project.company_id
    assert group.company_snapshot["full_name"] == project.company.full_name
    assert "taxpayer_id" not in response.json()["company_snapshot"]
    assert group.handoff.status == "READY"
    requests = AcceptanceBillingRequest.objects.filter(batch__approval_group_member__group=group)
    assert requests.count() == 2
    assert set(requests.values_list("company_id", flat=True)) == {project.company_id}
    assert set(requests.values_list("taxpayer_id", flat=True)) == {project.company.taxpayer_id}
    assert "taxpayer_id" not in pm.get(f"{GROUPS}/{group.pk}").json()["company_snapshot"]


def test_approval_rechecks_frozen_company_and_legacy_blocks_handoff():
    from tests.test_acceptance_groups import GROUPS, ready_group

    from modules.annotation.models import AcceptanceBatch

    pmo, _, _, _, first, _, data = ready_group()
    AcceptanceBatch.objects.filter(pk=first["acceptance_id"]).update(
        company=None, company_snapshot={}
    )
    response = post(pmo, GROUPS + "/approve", data)
    assert response.status_code == 409, response.content
    assert "核对" in response.json()["detail"]


@pytest.fixture
def invoice_group(settings, tmp_path):
    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
    settings.MEDIA_ROOT = tmp_path
    from tests.test_rev7_group_invoices import approved_group

    return approved_group()


def test_group_invoice_uses_subject_terms_and_preserves_snapshot(invoice_group):
    from datetime import date

    from tests.test_rev7_group_invoices import URL

    from modules.annotation.models import Customer, CustomerCompany
    from modules.annotation.models.settlement import SettlementInvoice, SettlementReceivable

    pmo, _, project, _, group, _, payload = invoice_group
    Customer.objects.filter(pk=project.customer_id).update(
        payment_terms_days=999, status="INACTIVE"
    )
    CustomerCompany.objects.filter(pk=project.company_id).update(payment_terms_days=23)
    response = post(pmo, URL, payload)
    assert response.status_code == 200, response.content
    invoice = SettlementInvoice.objects.get(pk=response.json()["id"])
    assert invoice.company_id == project.company_id
    assert invoice.company_snapshot["payment_terms_days"] == 23
    assert set(SettlementReceivable.objects.values_list("due_date", flat=True)) == {
        date(2026, 11, 12)
    }
    CustomerCompany.objects.filter(pk=project.company_id).update(status="INACTIVE")
    assert post(pmo, URL, payload).status_code == 200


def test_inactive_or_unresolved_subject_blocks_new_invoice(invoice_group):
    from tests.test_rev7_group_invoices import URL

    from modules.annotation.models import CustomerCompany

    pmo, _, project, _, _, _, payload = invoice_group
    CustomerCompany.objects.filter(pk=project.company_id).update(status="INACTIVE")
    response = post(pmo, URL, payload)
    assert response.status_code == 409, response.content
    assert "主体" in response.json()["detail"]


def test_company_sync_only_updates_same_company_pending_records(invoice_group):
    from django.contrib.auth import get_user_model

    from modules.annotation import services
    from modules.annotation.models import (
        AcceptanceBillingRequest,
        CompanyFinanceSync,
        CustomerCompany,
    )
    from modules.annotation.use_cases.company_finance_sync import process_company_finance_sync

    pmo, _, project, _, _, _, _ = invoice_group
    actor = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    company = CustomerCompany.objects.get(pk=project.company_id)
    result = services.save_customer_company(
        actor, {"version": company.version, "full_name": "主体修改名"}, company_id=company.pk
    )
    jobs = list(CompanyFinanceSync.objects.filter(company=company))
    assert len(jobs) == 2
    for job in jobs:
        assert process_company_finance_sync(job.pk)
    assert set(AcceptanceBillingRequest.objects.values_list("customer_full_name", flat=True)) == {
        "主体修改名"
    }
    assert "sync_status" in result


@pytest.mark.parametrize("terms,expected", [(30, "2026-11-19"), (None, None)])
def test_company_terms_sync_only_open_receivables_and_freezes_issued_data(
    invoice_group, terms, expected
):
    from datetime import date

    from django.contrib.auth import get_user_model
    from tests.test_rev7_group_invoices import URL

    from modules.annotation import services
    from modules.annotation.models import (
        AcceptanceBillingRequest,
        CompanyFinanceSync,
        CustomerCompany,
    )
    from modules.annotation.models.settlement import (
        ReceiptAllocation,
        SettlementInvoice,
        SettlementReceipt,
        SettlementReceivable,
    )
    from modules.annotation.use_cases.company_finance_sync import process_company_finance_sync

    pmo, _, project, _, _, _, payload = invoice_group
    actor = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    CustomerCompany.objects.filter(pk=project.company_id).update(payment_terms_days=7)
    response = post(pmo, URL, payload)
    assert response.status_code == 200, response.content
    invoice = SettlementInvoice.objects.get(pk=response.json()["id"])
    original_snapshot = invoice.company_snapshot.copy()
    first, second = list(SettlementReceivable.objects.order_by("pk"))
    for row, paid in [(first, first.amount), (second, 10)]:
        receipt = SettlementReceipt.objects.create(
            project_id=row.project_id,
            actor=actor,
            amount=paid,
            received_on=date(2026, 10, 21),
            reference=f"TEST-{row.pk}",
            idempotency_key=f"receipt-{row.pk}",
            request_hash="f" * 64,
            evidence_url="https://example.com",
        )
        ReceiptAllocation.objects.create(receipt=receipt, receivable=row, amount=paid, actor=actor)
    company = CustomerCompany.objects.get(pk=project.company_id)
    services.save_customer_company(
        actor,
        {"version": company.version, "payment_terms_days": terms, "full_name": "更正主体名称"},
        company_id=company.pk,
    )
    for job in CompanyFinanceSync.objects.filter(company=company):
        assert process_company_finance_sync(job.pk)
    first.refresh_from_db()
    second.refresh_from_db()
    invoice.refresh_from_db()
    assert first.due_date == date(2026, 10, 27)
    assert second.due_date == (date.fromisoformat(expected) if expected else None)
    assert invoice.company_snapshot == original_snapshot
    assert not AcceptanceBillingRequest.objects.filter(customer_full_name="更正主体名称").exists()


def test_company_sync_rechecks_target_company_and_retries_failed_only(invoice_group):
    from unittest.mock import patch

    from django.contrib.auth import get_user_model

    from modules.annotation import services
    from modules.annotation.models import (
        AcceptanceBillingRequest,
        CompanyFinanceSync,
        CustomerCompany,
    )
    from modules.annotation.use_cases.company_finance_sync import (
        MAX_ATTEMPTS,
        process_company_finance_sync,
    )

    pmo, _, project, _, _, _, _ = invoice_group
    actor = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    company = CustomerCompany.objects.get(pk=project.company_id)
    requests = list(AcceptanceBillingRequest.objects.order_by("pk"))
    other = CustomerCompany.objects.create(
        customer=company.customer,
        company_code="OTHER-SYNC",
        short_name="其他",
        full_name="其他公司",
        taxpayer_id="OTHER-SYNC-TAX",
        payment_terms_days=90,
    )
    AcceptanceBillingRequest.objects.filter(pk=requests[1].pk).update(company=other)
    services.save_customer_company(
        actor, {"version": company.version, "full_name": "修改公司全称"}, company_id=company.pk
    )
    jobs = list(CompanyFinanceSync.objects.filter(company=company))
    assert len(jobs) == 1
    job = jobs[0]
    with patch(
        "modules.annotation.use_cases.company_finance_sync._sync_billing", side_effect=RuntimeError
    ):
        for _ in range(MAX_ATTEMPTS + 2):
            assert not process_company_finance_sync(job.pk)
    job.refresh_from_db()
    assert job.attempts == MAX_ATTEMPTS and job.status == "FAILED"
    endpoint = f"/api/v1/annotation-projects/customer-companies/{company.pk}/sync/retry"
    assert post(pmo, endpoint, {}).status_code == 200
    assert process_company_finance_sync(job.pk)
    assert process_company_finance_sync(job.pk)
    requests[0].refresh_from_db()
    requests[1].refresh_from_db()
    assert requests[0].customer_full_name == "修改公司全称"
    assert requests[1].customer_full_name != "修改公司全称"


def test_legacy_customer_sync_does_not_touch_company_records(invoice_group):
    from modules.annotation.models import AcceptanceBillingRequest, Customer
    from modules.annotation.use_cases.catalog import sync_pending_billing_customer

    pmo, _, project, _, _, _, _ = invoice_group
    before = list(AcceptanceBillingRequest.objects.values_list("customer_full_name", flat=True))
    Customer.objects.filter(pk=project.customer_id).update(customer_full_name="错误父客户财务资料")
    sync_pending_billing_customer(Customer.objects.get(pk=project.customer_id))
    assert (
        list(AcceptanceBillingRequest.objects.values_list("customer_full_name", flat=True))
        == before
    )


def test_no_financial_change_does_not_schedule_company_sync(invoice_group):
    from django.contrib.auth import get_user_model

    from modules.annotation import services
    from modules.annotation.models import CompanyFinanceSync, CustomerCompany

    pmo, _, project, _, _, _, _ = invoice_group
    actor = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    company = CustomerCompany.objects.get(pk=project.company_id)
    services.save_customer_company(
        actor, {"version": company.version, "full_name": company.full_name}, company_id=company.pk
    )
    company.refresh_from_db()
    services.save_customer_company(
        actor, {"version": company.version, "short_name": "新简称"}, company_id=company.pk
    )
    assert not CompanyFinanceSync.objects.exists()


def test_public_acceptance_never_exposes_internal_company_snapshot():
    from modules.annotation.models import AcceptanceBatch

    _, pm, project, row, _ = setup_v2()
    batch = AcceptanceBatch.objects.get(pk=row["acceptance_id"])
    batch.company_snapshot["taxpayer_id"] = "SECRET-TAX"
    batch.save(update_fields=["company_snapshot"])
    response = pm.get(f"{BASE}/{batch.pk}")
    assert response.status_code == 200, response.content
    assert "SECRET-TAX" not in response.content.decode()


def test_unresolved_historical_group_reports_review_action_without_mutating_group():
    from unittest.mock import patch

    from tests.test_acceptance_groups import GROUPS, ready_group

    from modules.annotation.models import (
        AcceptanceApprovalGroup,
        AcceptanceGroupHandoff,
    )

    pmo, _, _, _, _, _, payload = ready_group()
    with patch(
        "modules.annotation.use_cases.acceptance_group_handoff.materialize_group_handoff",
        side_effect=RuntimeError,
    ):
        response = post(pmo, GROUPS + "/approve", payload)
    group = AcceptanceApprovalGroup.objects.get(pk=response.json()["id"])
    # Legacy fixture is a separate immutable original fact, not an update to an approved group.
    legacy = AcceptanceApprovalGroup.objects.create(
        customer=group.customer,
        total_amount=0,
        approved_by=group.approved_by,
        approved_at=group.approved_at,
        idempotency_key="historical",
        request_hash="f" * 64,
    )
    # Materialization itself must give the actionable review reason even without members.
    from ninja.errors import HttpError

    from modules.annotation.use_cases.acceptance_group_handoff import materialize_group_handoff

    handoff = AcceptanceGroupHandoff.objects.create(group=legacy)
    with pytest.raises(HttpError, match="核对"):
        materialize_group_handoff(legacy, handoff)
    assert legacy.company_id is None and legacy.company_snapshot == {}


def test_group_current_status_is_separate_from_frozen_display():
    from tests.test_acceptance_groups import GROUPS, ready_group

    from modules.annotation.models import CustomerCompany

    pmo, _, project, _, _, _, payload = ready_group()
    response = post(pmo, GROUPS + "/approve", payload)
    assert response.status_code == 200, response.content
    group_id = response.json()["id"]
    CustomerCompany.objects.filter(pk=project.company_id).update(status="INACTIVE")
    response = pmo.get(f"/api/v1/annotation-projects/finance-groups/{group_id}")
    assert response.status_code == 200, response.content
    assert response.json()["company_current_status"] == "INACTIVE"
    assert response.json()["company_snapshot"]["status"] == "ACTIVE"
    assert response.json()["can_create_invoice"] is False
    assert {fact["company_current_status"] for fact in response.json()["invoice_facts"]} == {
        "INACTIVE"
    }


def test_invoice_rechecks_billing_request_subject(invoice_group):
    from tests.test_rev7_group_invoices import URL

    from modules.annotation.models import AcceptanceBillingRequest

    pmo, _, _, _, group, _, payload = invoice_group
    AcceptanceBillingRequest.objects.filter(batch__approval_group_member__group=group).update(
        company=None, company_snapshot={}
    )
    response = post(pmo, URL, payload)
    assert response.status_code == 409, response.content
    assert "核对" in response.json()["detail"]


def test_latest_company_sync_supersedes_old_incomplete_targets(invoice_group):
    from django.contrib.auth import get_user_model

    from modules.annotation import services
    from modules.annotation.models import CompanyFinanceSync, CustomerCompany
    from modules.annotation.use_cases.company_finance_sync import (
        company_sync_status,
        process_company_finance_sync,
    )

    pmo, _, project, _, _, _, _ = invoice_group
    actor = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    company = CustomerCompany.objects.get(pk=project.company_id)
    services.save_customer_company(
        actor, {"version": company.version, "full_name": "早期更正"}, company_id=company.pk
    )
    company.refresh_from_db()
    services.save_customer_company(
        actor, {"version": company.version, "full_name": "最新更正"}, company_id=company.pk
    )
    company.refresh_from_db()
    for job in CompanyFinanceSync.objects.filter(company=company, company_version=company.version):
        assert process_company_finance_sync(job.pk)
    assert company_sync_status(company)["sync_status"] == "COMPLETE"


@pytest.mark.parametrize("relationship", ["project", "customer"])
def test_group_invoice_rejects_conflicting_billing_relationship(invoice_group, relationship):
    from tests.test_rev7_group_invoices import URL

    from modules.annotation.models import AcceptanceBillingRequest, Customer
    from modules.annotation.models.settlement import (
        InvoiceAllocation,
        SettlementInvoice,
        SettlementReceivable,
    )

    client, _, _, other, group, batches, payload = invoice_group
    request = AcceptanceBillingRequest.objects.get(batch=batches[0])
    if relationship == "project":
        request.project = other
    else:
        request.customer = Customer.objects.create(
            customer_code="WRONG-BILLING", customer_name="错误归属客户"
        )
    request.save(update_fields=[relationship])
    before = list(
        AcceptanceBillingRequest.objects.order_by("pk").values_list(
            "pk", "amount", "current_target_amount", "status"
        )
    )
    batch_amounts = list(group.members.order_by("pk").values_list("batch_id", "amount"))
    response = post(client, URL, payload)
    assert response.status_code == 409, response.content
    assert "核对" in response.json()["detail"]
    assert not SettlementInvoice.objects.exists()
    assert not InvoiceAllocation.objects.exists()
    assert not SettlementReceivable.objects.exists()
    assert (
        list(
            AcceptanceBillingRequest.objects.order_by("pk").values_list(
                "pk", "amount", "current_target_amount", "status"
            )
        )
        == before
    )
    assert list(group.members.order_by("pk").values_list("batch_id", "amount")) == batch_amounts


@pytest.mark.parametrize("relationship", ["project", "customer"])
def test_standalone_invoice_rejects_conflicting_billing_relationship(
    settings, tmp_path, relationship
):
    from django.contrib.auth import get_user_model
    from django.utils import timezone
    from tests.test_acceptance_v2 import invoice_file

    from modules.annotation.models import AcceptanceBillingRequest, Customer
    from modules.annotation.models.settlement import (
        InvoiceAllocation,
        SettlementInvoice,
        SettlementReceivable,
    )

    client, pm, project, row, _ = setup_v2()
    submitted = action(pm, row, "submit")
    assert submitted.status_code == 200, submitted.content
    accepted = action(client, submitted.json(), "review", approve=True)
    assert accepted.status_code == 200, accepted.content
    request = AcceptanceBillingRequest.objects.get(batch_id=row["acceptance_id"])
    if relationship == "project":
        other = Project.objects.get(pk=project.pk)
        other.pk = None
        other.project_code += "-WRONG"
        other.project_name += "错误归属项目"
        other.save(force_insert=True)
        request.project = other
    else:
        request.customer = Customer.objects.create(
            customer_code="WRONG-BILLING", customer_name="错误归属客户"
        )
    request.save(update_fields=[relationship])
    before = (request.amount, request.current_target_amount, request.status, request.batch.amount)
    actor = get_user_model().objects.get(pk=client.session["_auth_user_id"])
    payload = {
        "project_id": project.pk,
        "invoice_no": "RELATIONSHIP-CHECK",
        "issued_on": timezone.localdate().isoformat(),
        "amount": str(request.amount),
        "invoice_file_id": invoice_file(actor, project, settings, tmp_path),
        "evidence_url": "https://example.com/invoice",
        "idempotency_key": "relationship-check",
        "allocations": [{"batch_id": request.batch_id, "amount": str(request.amount)}],
    }
    response = post(client, "/api/v1/annotation-projects/settlement/invoices", payload)
    assert response.status_code == 409, response.content
    assert "核对" in response.json()["detail"]
    assert not SettlementInvoice.objects.exists()
    assert not InvoiceAllocation.objects.exists()
    assert not SettlementReceivable.objects.exists()
    request.refresh_from_db()
    assert (
        request.amount,
        request.current_target_amount,
        request.status,
        request.batch.amount,
    ) == before
