import time
from uuid import uuid4

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def configure(settings, tmp_path):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False
    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
    settings.MEDIA_ROOT = tmp_path


def measure(label, call):
    started = time.perf_counter()
    with CaptureQueriesContext(connection) as captured:
        result = call()
    row = {
        "label": label,
        "queries": len(captured),
        "sql_ms": round(sum(float(q["time"]) for q in captured) * 1000, 2),
        "wall_ms": round((time.perf_counter() - started) * 1000, 2),
        "count": result.get("count"),
        "items": len(result.get("items", [])),
    }
    assert len(captured) <= 55, row
    print(row)
    return result


@pytest.mark.parametrize("historical", [False, True])
def test_submitted_application_growth(historical):
    from tests.test_acceptance_read_performance import clone_batch
    from tests.test_acceptance_v2 import post
    from tests.test_billing_applications import BASE, accepted_pair, application_payload

    from modules.annotation.models import (
        AcceptanceBatch,
        AcceptanceBillingRequest,
        BillingApplication,
        BillingApplicationMember,
    )
    from modules.annotation.services import invoice_matters

    pmo, _, _, _, rows = accepted_pair()
    result = post(pmo, BASE, application_payload(rows[:1]))
    assert result.status_code == 200, result.content
    actor = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    app_id = result.json()["id"]
    version = result.json()["version"]
    batch = AcceptanceBatch.objects.get(pk=rows[0]["acceptance_id"])
    original_request_id = AcceptanceBillingRequest.objects.get(batch=batch).pk
    original_member = BillingApplicationMember.objects.get(application_id=app_id)
    for n in range(1, 51):
        if n > 1:
            copied_batch = clone_batch(batch, n + 10)
            copied_request = AcceptanceBillingRequest.objects.get(pk=original_request_id)
            copied_request.pk = None
            copied_request.batch = copied_batch
            copied_request.acceptance_no = copied_batch.acceptance_no
            copied_request.save()
            copied_app = BillingApplication.objects.get(pk=app_id)
            copied_app.pk = None
            copied_app.finance_work_item = None
            copied_app.idempotency_key = str(uuid4())
            copied_app.save()
            BillingApplicationMember.objects.create(
                application=copied_app,
                batch=copied_batch,
                billing_request=copied_request,
                target_amount=original_member.target_amount,
                snapshot={**original_member.snapshot, "acceptance_no": copied_batch.acceptance_no},
            )
        if historical:
            current_app = copied_app if n > 1 else BillingApplication.objects.get(pk=app_id)
            current_batch = copied_batch if n > 1 else batch
            current_request = (
                copied_request
                if n > 1
                else AcceptanceBillingRequest.objects.get(pk=original_request_id)
            )
            for record in (current_app, current_batch, current_request):
                attribute_company(record, batch.project.company, actor)
        if n in (1, 10, 50):
            result = measure(
                f"invoice_matters submitted={n} historical={historical} limit=1",
                lambda: invoice_matters(actor, limit=1),
            )
            assert result["count"] == n + 1
            assert result["items"][0]["source_type"] == "APPLICATION"
            assert result["items"][0]["status"] == "PENDING"
    from decimal import Decimal

    request = AcceptanceBillingRequest.objects.get(pk=original_request_id)
    request.current_target_amount = request.current_target_amount + Decimal("1.00")
    request.save(update_fields=["current_target_amount"])
    stale = invoice_matters(actor, status="NEEDS_INFO", limit=1)
    assert stale["count"] == 1
    assert stale["items"][0]["source_id"] == app_id
    assert stale["items"][0]["source_status"] == "NEEDS_RECONFIRMATION"
    assert invoice_matters(actor, status="PENDING", limit=1)["count"] == 49
    application = BillingApplication.objects.get(pk=app_id)
    assert application.version == version
    assert application.status == "SUBMITTED"
    assert BillingApplicationMember.objects.filter(active=True).count() == 50


@pytest.mark.parametrize("historical", [False, True])
def test_group_page_growth(historical):
    from tests.test_acceptance_read_performance import clone_batch
    from tests.test_rev7_group_invoices import approved_group

    from modules.annotation.models import (
        AcceptanceApprovalGroup,
        AcceptanceApprovalMember,
        AcceptanceGroupHandoff,
    )
    from modules.annotation.services import acceptance_groups

    pmo, _, _, _, original, batches, _ = approved_group()
    actor = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    original_member = original.members.first()
    company = original.company
    for n in range(1, 51):
        if n > 1:
            group = AcceptanceApprovalGroup.objects.get(pk=original.pk)
            group.pk = None
            group.idempotency_key = str(uuid4())
            group._state.adding = True
            group.save()
            batch = clone_batch(batches[0], n + 10)
            AcceptanceApprovalMember.objects.create(
                group=group,
                batch=batch,
                amount=original_member.amount,
                source_event=original_member.source_event,
                snapshot=original_member.snapshot,
            )
            AcceptanceGroupHandoff.objects.create(group=group, status="READY")
        if historical:
            attribute_company(group if n > 1 else original, company, actor)
        if n in (1, 10, 50):
            result = measure(
                f"finance_groups page={n} historical={historical}",
                lambda n=n: acceptance_groups(actor, finance=True, limit=n),
            )
            assert result["count"] == n
            assert len(result["items"]) == n


def test_customer_badge_queries_are_bounded():
    from tests.test_billing_applications import accepted_pair

    from modules.annotation.models import Customer
    from modules.annotation.services import customers

    pmo, _, _, _, _ = accepted_pair()
    actor = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    for n in range(2, 51):
        Customer.objects.create(customer_code=f"PERF-C-{n}", customer_name=f"Performance {n}")
    for n in (1, 10, 50):
        result = measure(f"customers page={n}", lambda n=n: customers(actor, limit=n))
        assert len(result["items"]) == n


@pytest.mark.parametrize("size", [2, 10, 50])
@pytest.mark.parametrize("historical", [False, True])
def test_candidate_event_materialization_is_page_bounded(monkeypatch, size, historical):
    from tests.test_acceptance_read_performance import clone_batch
    from tests.test_billing_applications import accepted_pair

    from modules.annotation.models import AcceptanceBatch, AcceptanceBillingRequest, AcceptanceEvent
    from modules.annotation.services import billing_application_candidates

    pmo, _, _, _, rows = accepted_pair()
    actor = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    batch = AcceptanceBatch.objects.get(pk=rows[0]["acceptance_id"])
    original_request_id = AcceptanceBillingRequest.objects.get(batch=batch).pk
    for index in range(2, size):
        copied_batch = clone_batch(batch, index + 10)
        request = AcceptanceBillingRequest.objects.get(pk=original_request_id)
        request.pk = None
        request.batch = copied_batch
        request.acceptance_no = copied_batch.acceptance_no
        request.save()
    if historical:
        company = batch.project.company
        for record in AcceptanceBatch.objects.all():
            attribute_company(record, company, actor)
        for request in AcceptanceBillingRequest.objects.all():
            attribute_company(request, company, actor)
    loaded_event_batches = set()
    original_from_db = AcceptanceEvent.from_db

    def from_db(cls, db, fields, values):
        event = original_from_db(db, fields, values)
        loaded_event_batches.add(event.batch_id)
        return event

    monkeypatch.setattr(AcceptanceEvent, "from_db", classmethod(from_db))
    result = measure(
        f"billing candidates={size} historical={historical} limit=1",
        lambda: billing_application_candidates(actor, limit=1),
    )
    assert result["count"] == size
    assert len(result["items"]) == 1
    assert loaded_event_batches == {result["items"][0]["acceptance_id"]}


def test_customer_sync_badges_keep_failure_precedence_and_first_error():
    from tests.test_billing_applications import accepted_pair

    from modules.annotation.models import Customer
    from modules.annotation.models.customer_finance_sync import CustomerFinanceSync
    from modules.annotation.services import customers

    pmo, _, _, _, _ = accepted_pair()
    actor = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    customer = Customer.objects.first()
    for index, (status, error) in enumerate(
        [("PENDING", ""), ("FAILED", ""), ("FAILED", "later error"), ("COMPLETE", "old error")],
        start=1,
    ):
        CustomerFinanceSync.objects.create(
            customer=customer,
            actor=actor,
            customer_version=customer.version,
            target_type="BILLING",
            target_id=index,
            status=status,
            error=error,
        )
    result = customers(actor)
    row = next(item for item in result["items"] if item["customer_id"] == customer.pk)
    assert row["sync_status"] == "FAILED"
    assert row["sync_error"] == ""
    CustomerFinanceSync.objects.filter(customer=customer, status="FAILED").update(status="COMPLETE")
    row = next(item for item in customers(actor)["items"] if item["customer_id"] == customer.pk)
    assert row["sync_status"] == "PENDING"
    CustomerFinanceSync.objects.filter(customer=customer).update(status="COMPLETE")
    row = next(item for item in customers(actor)["items"] if item["customer_id"] == customer.pk)
    assert row["sync_status"] == "COMPLETE"
    assert row["sync_error"] == ""


@pytest.mark.parametrize("source", ["batch", "request"])
@pytest.mark.parametrize("field", ["company_id", "customer_id"])
@pytest.mark.parametrize("bad_value", [None, "invalid", -1])
def test_invalid_frozen_company_stays_candidate_until_finance_confirms(source, field, bad_value):
    """Source company snapshots are history; finance confirmation gates invoicing."""
    from ninja.errors import HttpError
    from tests.test_billing_applications import accepted_pair, application_payload

    from modules.annotation.models import (
        AcceptanceBatch,
        AcceptanceBillingRequest,
        BillingApplication,
    )
    from modules.annotation.services import (
        billing_application_candidates,
        billing_application_confirm_company,
        billing_application_create,
        billing_application_detail,
    )
    from modules.annotation.use_cases.billing_applications import (
        application_members,
        validate_application_targets,
    )

    pmo, _, project, _, rows = accepted_pair()
    actor = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    batch = AcceptanceBatch.objects.get(pk=rows[0]["acceptance_id"])
    record = batch if source == "batch" else AcceptanceBillingRequest.objects.get(batch=batch)
    type(record).objects.filter(pk=record.pk).update(
        company_snapshot={**record.company_snapshot, field: bad_value}
    )
    source_ids = {row["acceptance_id"] for row in rows}

    page = measure(
        f"billing candidates invalid frozen {source}.{field}={bad_value!r} limit=1",
        lambda: billing_application_candidates(actor, limit=1),
    )
    assert page["count"] == 2
    assert [item["acceptance_id"] for item in page["items"]] == [min(source_ids)]
    full = billing_application_candidates(actor, limit=50)
    assert full["count"] == 2
    assert {item["acceptance_id"] for item in full["items"]} == source_ids

    created = billing_application_create(actor, application_payload(rows))
    application = BillingApplication.objects.get(pk=created["id"])
    assert application.company_id is None
    assert application.company_confirmed_at is None
    detail = billing_application_detail(actor, application.pk, finance=True)
    assert detail["needs_reconfirmation"] is False
    assert detail["can_confirm_company"] is True
    assert detail["can_create_invoice"] is False
    with pytest.raises(HttpError) as unconfirmed:
        validate_application_targets(application, application_members(application))
    assert unconfirmed.value.status_code == 409

    confirmed = billing_application_confirm_company(
        actor,
        application.pk,
        {
            "company_id": project.company_id,
            "version": application.version,
            "idempotency_key": "confirm-valid-company",
        },
    )
    assert confirmed["can_create_invoice"] is True
    application.refresh_from_db()
    assert application.company_id == project.company_id
    validate_application_targets(application, application_members(application))
    assert type(record).objects.get(pk=record.pk).company_snapshot[field] == bad_value


def attribute_company(record, company, actor):
    from django.utils import timezone

    from modules.annotation.models import CompanyHistoricalAttribution, CompanyHistoricalReview
    from modules.annotation.use_cases.customer_companies import basic_company_snapshot

    review = CompanyHistoricalReview.objects.create(
        batch_key=str(uuid4()),
        item_key="performance",
        manifest_digest="a" * 64,
        source_model=record._meta.model_name,
        source_id=record.pk,
        target_customer_id=company.customer_id,
        target_company=company,
        reviewer=actor,
        executor=actor,
        reviewed_at=timezone.now(),
        status="APPLIED",
    )
    CompanyHistoricalAttribution.objects.create(
        source_model=record._meta.model_name,
        source_id=record.pk,
        company=company,
        company_snapshot=basic_company_snapshot(company),
        review=review,
    )
    # Construct synthetic pre-attribution history, including immutable approval facts.
    type(record)._base_manager.filter(pk=record.pk).update(company_id=None)
