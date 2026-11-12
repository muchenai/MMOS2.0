import pytest
from pydantic import ValidationError

from modules.annotation.schemas import CustomerCreate, CustomerInput, CustomerOut


def test_customer_normal_contract_rejects_historical_contact_and_manual_identifiers():
    payload = dict(
        customer_name="客户",
        project_prefix="MC",
        customer_full_name="客户全称",
        taxpayer_id="TAX",
        idempotency_key="create-1",
    )
    for field in ("contact_name", "customer_code"):
        with pytest.raises(ValidationError):
            CustomerCreate(**payload, **{field: "OLD"})
    assert "contact_name" not in CustomerOut.model_fields
    assert "contact_name" not in CustomerInput.model_fields


def test_customer_create_accepts_idempotency_and_optional_billing_fields():
    row = CustomerCreate(
        customer_name="客户",
        project_prefix="MC",
        customer_full_name="客户全称",
        taxpayer_id="TAX",
        idempotency_key="create-1",
    )
    assert row.idempotency_key == "create-1"
    assert row.invoice_project_name == ""


@pytest.fixture
def customer_actor(settings):
    from django.contrib.auth.models import Permission

    from granular_helpers import create_ready_actor

    actor, _ = create_ready_actor(settings)
    actor.user_permissions.add(Permission.objects.get(codename="manage_customers"))
    return actor


def create(actor, **overrides):
    from finance_test_helpers import saved_customer_model as save_customer

    return save_customer(
        actor,
        {
            "customer_name": "Customer",
            "customer_full_name": "Customer Ltd",
            "taxpayer_id": "TAX",
            "idempotency_key": "create-1",
            **overrides,
        },
    )


@pytest.mark.django_db
def test_customer_create_replay_keeps_identifiers_and_rejects_changed_payload(customer_actor):
    from ninja.errors import HttpError

    from finance_test_helpers import saved_customer_model as save_customer
    from modules.annotation.models import Customer, CustomerNumberSequence
    from modules.audit.models import BusinessOperation

    first = create(customer_actor)
    second = create(customer_actor)
    assert second.pk == first.pk
    assert Customer.objects.count() == 1
    assert CustomerNumberSequence.objects.get(pk="customer").customer_code_value == 1
    assert BusinessOperation.objects.filter(action="customer.create_replayed").count() == 1
    with pytest.raises(HttpError, match="幂等键"):
        create(customer_actor, customer_name="Other")
    first.contact_name = "Historical"
    first.save(update_fields=["contact_name"])
    changed = save_customer(
        customer_actor, {"customer_name": "Changed", "version": first.version}, customer_id=first.pk
    )
    assert changed.contact_name == "Historical"
    assert changed.requires_quotation_signing is False


@pytest.mark.django_db
def test_disable_replay_and_reenable_rejection(customer_actor):
    from ninja.errors import HttpError

    from finance_test_helpers import saved_customer_model as save_customer

    row = create(customer_actor)
    data = {"customer_name": row.customer_name, "status": "INACTIVE", "version": row.version}
    disabled = save_customer(customer_actor, data, customer_id=row.pk)
    replay = save_customer(customer_actor, data, customer_id=row.pk)
    assert replay.version == disabled.version
    with pytest.raises(HttpError, match="重新启用"):
        save_customer(
            customer_actor,
            {**data, "status": "ACTIVE", "version": replay.version},
            customer_id=row.pk,
        )


@pytest.mark.django_db
def test_delete_replay_has_audit_and_no_duplicate_effect(customer_actor):
    from modules.annotation.use_cases.catalog import delete_customer
    from modules.audit.models import BusinessOperation

    row = create(customer_actor)
    assert delete_customer(customer_actor, row.pk, version=row.version) == delete_customer(
        customer_actor, row.pk, version=row.version
    )
    assert BusinessOperation.objects.filter(action="customer.deleted").count() == 1
    assert BusinessOperation.objects.filter(action="customer.delete_replayed").count() == 1


@pytest.mark.django_db
def test_sync_partial_failure_retains_success_and_retries_latest_values(
    customer_actor, monkeypatch
):
    from modules.annotation.models.customer_finance_sync import CustomerFinanceSync
    from modules.annotation.use_cases import customer_finance_sync as sync

    customer = create(customer_actor)
    jobs = [
        CustomerFinanceSync.objects.create(
            customer=customer,
            customer_version=1,
            actor=customer_actor,
            target_type="BILLING",
            target_id=i,
        )
        for i in (1, 2)
    ]
    calls = []

    def failure(row, target_id):
        calls.append((row.customer_full_name, target_id))
        if target_id == 2:
            raise ValueError("private data must not leak")

    monkeypatch.setattr(sync, "_sync_billing", failure)
    assert sync.process_customer_finance_sync(jobs[0].pk)
    assert not sync.process_customer_finance_sync(jobs[1].pk)
    state = sync.customer_sync_result(customer)
    assert state.sync_status == "FAILED"
    assert "private" not in state.sync_error
    customer.customer_full_name = "Latest"
    customer.save(update_fields=["customer_full_name"])
    monkeypatch.setattr(
        sync,
        "_sync_billing",
        lambda row, target_id: calls.append((row.customer_full_name, target_id)),
    )
    assert sync.process_customer_finance_sync(jobs[0].pk)
    assert sync.process_customer_finance_sync(jobs[1].pk)
    assert calls == [("Customer Ltd", 1), ("Customer Ltd", 2), ("Latest", 2)]
    assert sync.customer_sync_result(customer).sync_status == "COMPLETE"


@pytest.mark.django_db
def test_pending_projection_updates_but_completed_request_is_immutable(
    settings, tmp_path, monkeypatch
):
    from django.contrib.auth import get_user_model
    from tests.test_customer_billing_and_confirmation import one_acceptance_project

    from modules.annotation.models.customer_finance_sync import CustomerFinanceSync
    from modules.annotation.use_cases.customer_finance_sync import (
        process_customer_finance_sync,
        schedule_customer_finance_sync,
    )

    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
    settings.MEDIA_ROOT = tmp_path
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False
    result = one_acceptance_project()
    pmo, project, request = result[0], result[2], result[5]
    actor = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    customer = project.customer
    customer.customer_full_name = "Latest name"
    customer.version += 1
    customer.save()
    schedule_customer_finance_sync(actor, customer, recalculate_dates=False)
    job = CustomerFinanceSync.objects.get(customer=customer)
    assert process_customer_finance_sync(job.pk)
    request.refresh_from_db()
    assert request.customer_full_name == "Latest name"
    request.status = "COMPLETED"
    request.save(update_fields=["status"])
    customer.customer_full_name = "Changed after confirmation"
    customer.save()
    job.status = "FAILED"
    job.save(update_fields=["status"])
    assert process_customer_finance_sync(job.pk)
    request.refresh_from_db()
    assert request.customer_full_name == "Latest name"


@pytest.mark.django_db(transaction=True)
def test_concurrent_create_key_allocates_one_customer(customer_actor):
    from concurrent.futures import ThreadPoolExecutor

    from django.contrib.auth import get_user_model
    from django.db import close_old_connections

    from modules.annotation.models import Customer

    actor_id = customer_actor.pk

    def submit():
        close_old_connections()
        try:
            return create(get_user_model().objects.get(pk=actor_id)).pk
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        ids = list(pool.map(lambda _: submit(), range(2)))
    assert ids[0] == ids[1]
    assert Customer.objects.filter(pk=ids[0]).count() == 1


@pytest.mark.django_db
@pytest.mark.parametrize("stale", [False, True])
def test_unchanged_active_customer_replay_keeps_version_and_sync_jobs(customer_actor, stale):
    from finance_test_helpers import saved_customer_model as save_customer
    from modules.annotation.models.customer_finance_sync import CustomerFinanceSync
    from modules.audit.models import BusinessOperation

    customer = create(customer_actor)
    changed = save_customer(
        customer_actor,
        {"customer_name": "Changed", "version": customer.version},
        customer_id=customer.pk,
    )
    job = CustomerFinanceSync.objects.create(
        customer=changed,
        customer_version=changed.version,
        actor=customer_actor,
        target_type="BILLING",
        target_id=1,
    )
    result = save_customer(
        customer_actor,
        {"customer_name": "Changed", "version": customer.version if stale else changed.version},
        customer_id=customer.pk,
    )
    assert result.version == changed.version
    result.refresh_from_db()
    assert result.version == changed.version
    assert list(CustomerFinanceSync.objects.values_list("pk", flat=True)) == [job.pk]
    assert (
        BusinessOperation.objects.filter(action="customer.unchanged", object_id=customer.pk).count()
        == 1
    )


@pytest.mark.django_db
def test_unexpected_customer_save_error_rolls_back_and_audits_safe_reason(
    customer_actor, monkeypatch
):
    from modules.annotation.use_cases import catalog
    from modules.audit.models import BusinessOperation

    customer = create(customer_actor)

    def fail(*args, **kwargs):
        raise RuntimeError("sensitive backend details")

    monkeypatch.setattr(catalog, "schedule_customer_finance_sync", fail)
    with pytest.raises(RuntimeError, match="sensitive backend details"):
        catalog.save_customer(
            customer_actor,
            {"customer_name": "Rollback", "version": customer.version},
            customer_id=customer.pk,
        )
    customer.refresh_from_db()
    assert customer.customer_name == "Customer"
    assert customer.version == 1
    audit = BusinessOperation.objects.get(action="customer.failed", object_id=customer.pk)
    assert audit.reason == "RuntimeError"
    assert not BusinessOperation.objects.filter(
        action="customer.updated", object_id=customer.pk
    ).exists()
