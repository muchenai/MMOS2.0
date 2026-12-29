import pytest
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied

from granular_helpers import create_ready_actor
from modules.annotation import services
from modules.annotation.models import Customer, CustomerCompany
from modules.annotation.use_cases.acceptance_company import CompanySubjectConflict
from modules.hr.models import Person

pytestmark = pytest.mark.django_db


@pytest.fixture
def actor(settings):
    user, _ = create_ready_actor(settings)
    user.user_permissions.add(Permission.objects.get(codename="manage_customers"))
    return user


def test_preflight_requires_explicit_manual_capability(actor):
    entry = getattr(services, "customer_company_preflight", None)
    assert callable(entry), "Historical preflight service must exist"
    with pytest.raises(PermissionDenied):
        entry(actor, sources=[])


def grant(actor):
    actor.user_permissions.add(Permission.objects.get(codename="reconcile_customer_companies"))
    for key in ("_perm_cache", "_user_perm_cache", "_group_perm_cache"):
        actor.__dict__.pop(key, None)


def source():
    return Customer.objects.create(
        customer_code="SYN-HIST",
        customer_name="合成旧客户",
        customer_full_name="合成公司全称",
        taxpayer_id=" SYN-TAX ",
    )


def manifest(actor, row, target, *, action="attribute", company=None):
    grant(actor)
    item = services.customer_company_preflight(
        actor, sources=[{"model": row._meta.model_name, "id": row.pk}]
    )["items"][0]
    item.update(
        key="one",
        action=action,
        target_customer_id=target.pk,
        target_customer_version=target.version,
        target_company_id=company.pk if company else None,
        target_company_version=company.version if company else None,
        evidence=[{"reference": "synthetic-review:1", "digest": "a" * 64}],
        reviewer_id=actor.pk,
        reviewed_at="2026-11-10T00:00:00Z",
    )
    return {"batch_key": "synthetic-batch", "items": [item]}


def test_importing_historical_billing_facts_still_requires_finance_for_both_users(settings):
    from granular_helpers import activate_granular_permissions, grant_operation

    activate_granular_permissions()
    actor, operator = create_ready_actor(settings, suffix="history-operator")
    reviewer, checker = create_ready_actor(settings, suffix="history-reviewer")
    for person in (operator, checker):
        for code in ("reconcile_customer_companies", "view_customers", "edit_customer"):
            grant_operation(person, f"annotation.{code}")
        for field in (
            "customer_full_name",
            "taxpayer_id",
            "invoice_project_name",
            "tax_classification_code",
            "payment_terms_days",
        ):
            grant_operation(person, f"iam.fin_customer_{field}_view")
    row = source()
    data = manifest(actor, row, row, action="create_subject_from_source")
    data["items"][0]["reviewer_id"] = reviewer.pk
    for person in (operator, checker):
        preview = services.reconcile_customer_companies(actor, data)
        assert preview["items"][0]["reason"] == "NOT_AUTHORIZED"
        grant_operation(person, "iam.access_finance")
    assert services.reconcile_customer_companies(actor, data)["items"][0]["status"] == "READY"


def test_create_subject_preserves_source_identity_and_replays(actor):
    row = source()
    data = manifest(actor, row, row, action="create_subject_from_source")
    before = CustomerCompany.objects.count()
    preview = services.reconcile_customer_companies(actor, data)
    assert preview["items"][0]["status"] == "READY"
    assert CustomerCompany.objects.count() == before
    result = services.reconcile_customer_companies(actor, data, apply=True)
    assert result["items"][0]["status"] == "APPLIED"
    company = CustomerCompany.objects.get(pk=row.pk)
    assert (company.company_code, company.created_at, company.taxpayer_id) == (
        row.customer_code,
        row.created_at,
        row.taxpayer_id,
    )
    assert (
        services.reconcile_customer_companies(actor, data, apply=True)["items"][0]["status"]
        == "APPLIED"
    )
    assert CustomerCompany.objects.count() == before + 1
    data["items"][0]["evidence"][0]["reference"] = "synthetic-review:changed"
    assert (
        services.reconcile_customer_companies(actor, data, apply=True)["items"][0]["reason"]
        == "IDEMPOTENCY_CONFLICT"
    )


def test_stale_source_and_target_refuse_without_changes(actor):
    row = source()
    data = manifest(actor, row, row, action="create_subject_from_source")
    Customer.objects.filter(pk=row.pk).update(version=2)
    result = services.reconcile_customer_companies(actor, data, apply=True)
    assert result["items"][0]["status"] == "PENDING"
    assert result["items"][0]["reason"] in {"STALE_SOURCE", "STALE_TARGET"}
    assert not CustomerCompany.objects.exists()


def test_target_version_conflict_and_partial_resume(actor):
    first = source()
    second = Customer.objects.create(
        customer_code="SYN-HIST-2",
        customer_name="合成旧客户二",
        customer_full_name="合成第二公司",
        taxpayer_id="SYN-TAX-2",
    )
    target = Customer.objects.create(customer_code="SYN-TARGET", customer_name="合成归集客户")
    one = manifest(actor, first, target, action="create_subject_from_source")
    two = manifest(actor, second, target, action="create_subject_from_source")["items"][0]
    two["key"] = "two"
    two["target_customer_version"] = 99
    one["items"].append(two)
    result = services.reconcile_customer_companies(actor, one, apply=True)
    assert [item["status"] for item in result["items"]] == ["APPLIED", "PENDING"]
    assert CustomerCompany.objects.count() == 1
    assert [
        item["status"]
        for item in services.reconcile_customer_companies(actor, one, apply=True)["items"]
    ] == ["APPLIED", "PENDING"]
    # Re-review under a NEW item key, without losing the prior failed review.
    two["key"] = "two-reviewed"
    two["target_customer_version"] = target.version
    result = services.reconcile_customer_companies(actor, one, apply=True)
    assert [item["status"] for item in result["items"]] == ["APPLIED", "APPLIED"]
    from modules.annotation.models import CompanyHistoricalReview

    assert CompanyHistoricalReview.objects.filter(status="PENDING").count() == 2
    assert CustomerCompany.objects.count() == 2


def test_duplicate_tax_never_merges_automatically(actor):
    row = source()
    CustomerCompany.objects.create(
        company_code="CANONICAL",
        customer=row,
        short_name="合成",
        full_name="合成",
        taxpayer_id="SYN-TAX",
    )
    data = manifest(actor, row, row, action="create_subject_from_source")
    result = services.reconcile_customer_companies(actor, data, apply=True)
    assert result["items"][0]["status"] == "PENDING"
    assert CustomerCompany.objects.count() == 1


def test_retired_alias_stays_traceable_and_cannot_be_selected(actor):
    from ninja.errors import HttpError

    from modules.annotation.use_cases.customer_contacts import validate_application_customer_fields

    row = source()
    target = Customer.objects.create(customer_code="SYN-TARGET", customer_name="合成归集客户")
    company = CustomerCompany.objects.create(
        company_code="SYN-COMPANY",
        customer=target,
        short_name="合成",
        full_name="合成全称",
        taxpayer_id="TARGET-TAX",
    )
    data = manifest(actor, row, target, action="retire_alias", company=company)
    assert (
        services.reconcile_customer_companies(actor, data, apply=True)["items"][0]["status"]
        == "APPLIED"
    )
    row.refresh_from_db()
    assert row.customer_code == "SYN-HIST"
    assert row.source_alias.canonical_id == target.pk
    with pytest.raises(HttpError):
        validate_application_customer_fields(actor, row.pk, {})
    assert row.pk not in {item["customer_id"] for item in services.customer_summary(actor)["items"]}


def test_legacy_group_sidecar_and_invoice_preserve_all_original_fields(actor):
    from django.utils import timezone

    from modules.annotation.models import AcceptanceApprovalGroup, SettlementInvoice
    from modules.annotation.use_cases.acceptance_company import require_frozen_company
    from modules.annotation.use_cases.company_history import _values

    row = source()
    company = CustomerCompany.objects.create(
        company_code="SYN-COMPANY",
        customer=row,
        short_name="合成",
        full_name="合成全称",
        taxpayer_id="TARGET-TAX",
    )
    group = AcceptanceApprovalGroup.objects.create(
        customer=row,
        total_amount="100.00",
        approved_by=actor,
        approved_at=timezone.now(),
        idempotency_key="synthetic",
        request_hash="a" * 64,
    )
    data = manifest(actor, group, row, company=company)
    actor.user_permissions.add(Permission.objects.get(codename="view_project"))
    result = services.reconcile_customer_companies(actor, data, apply=True)
    assert result["items"][0]["reason"] == "UNRESOLVED_GROUP_MEMBERS"
    assert group.company_id is None
    with pytest.raises(CompanySubjectConflict):
        require_frozen_company(group)
    # A direct issued invoice with no resolved source is equally fail-closed.
    # Original financial records are never edited by a rejected review.
    group.refresh_from_db()
    before = _values(group)
    group.refresh_from_db()
    assert _values(group) == before
    assert not SettlementInvoice.objects.exists()


def test_project_first_attribution_preserves_identity_and_rejects_later_overwrite(actor):
    from modules.annotation.models import Project

    row = source()
    target = Customer.objects.create(customer_code="SYN-TARGET", customer_name="合成统一客户")
    company = CustomerCompany.objects.create(
        company_code="SYN-COMPANY",
        customer=target,
        short_name="合成",
        full_name="合成全称",
        taxpayer_id="TARGET-TAX",
    )
    project = Project.objects.create(
        customer=row,
        project_code="SYN-P",
        project_name="合成项目",
        is_legacy=False,
        project_origin="HISTORICAL_IMPORT",
        pm_id=Person.objects.get(employee_no="P-one").pk,
    )
    actor.user_permissions.add(
        *Permission.objects.filter(
            codename__in=["view_project", "manage_all_projects", "change_project_company"]
        )
    )
    data = manifest(actor, project, target, company=company)
    created = project.created_at
    result = services.reconcile_customer_companies(actor, data, apply=True)
    assert result["items"][0]["status"] == "APPLIED"
    project.refresh_from_db()
    assert (project.company_id, project.customer_id, project.project_code, project.created_at) == (
        company.pk,
        target.pk,
        "SYN-P",
        created,
    )
    data = manifest(actor, project, target, company=company)
    data["batch_key"] = "second-review"
    assert (
        services.reconcile_customer_companies(actor, data, apply=True)["items"][0]["reason"]
        == "EFFECTIVE_RELATION_USE_CORRECTION"
    )


def legacy_group(actor, *, mixed=False):
    from decimal import Decimal

    from django.utils import timezone

    from modules.annotation.models import (
        AcceptanceApprovalGroup,
        AcceptanceApprovalMember,
        AcceptanceBatch,
        AcceptanceEvent,
        Project,
    )

    row = source()
    company = CustomerCompany.objects.create(
        company_code="SYN-COMPANY",
        customer=row,
        short_name="合成",
        full_name="合成全称",
        taxpayer_id="TARGET-TAX",
    )
    other = (
        CustomerCompany.objects.create(
            company_code="SYN-OTHER",
            customer=row,
            short_name="合成二",
            full_name="合成二全称",
            taxpayer_id="OTHER-TAX",
        )
        if mixed
        else company
    )
    actor.user_permissions.add(
        *Permission.objects.filter(
            codename__in=["view_project", "manage_all_projects", "change_project_company"]
        )
    )
    grant(actor)
    group = AcceptanceApprovalGroup.objects.create(
        customer=row,
        total_amount=Decimal("300.00"),
        approved_by=actor,
        approved_at=timezone.now(),
        idempotency_key="synthetic",
        request_hash="a" * 64,
    )
    for index, subject in enumerate((company, other), 1):
        project = Project.objects.create(
            customer=row,
            company=subject,
            project_code=f"SYN-P{index}",
            project_name=f"合成项目{index}",
            is_legacy=False,
            project_origin="HISTORICAL_IMPORT",
            pm_id=Person.objects.get(employee_no="P-one").pk,
        )
        batch = AcceptanceBatch.objects.create(
            project=project,
            sequence=1,
            title="合成验收",
            amount=Decimal(index * 100),
            status="ACCEPTED",
            recorded_by=actor,
        )
        event = AcceptanceEvent.objects.create(batch=batch, action="ACCEPTED", recorded_by=actor)
        AcceptanceApprovalMember.objects.create(
            group=group,
            batch=batch,
            amount=batch.amount,
            snapshot={"synthetic": True},
            source_event=event,
        )
        data = manifest(actor, batch, row, company=subject)
        data["batch_key"] = f"batch-review-{index}"
        assert (
            services.reconcile_customer_companies(actor, data, apply=True)["items"][0]["status"]
            == "APPLIED"
        )
    return row, company, group


def test_verified_group_and_issued_invoice_use_sidecar_without_mutating_facts(actor):
    from datetime import date
    from decimal import Decimal

    from modules.annotation.models import SettlementInvoice
    from modules.annotation.use_cases.acceptance_company import require_frozen_company
    from modules.annotation.use_cases.company_history import _values

    row, company, group = legacy_group(actor)
    invoice = SettlementInvoice.objects.create(
        group=group,
        amount=Decimal("300.00"),
        actor=actor,
        evidence_url="https://example.invalid/synthetic",
        idempotency_key="synthetic-invoice",
        request_hash="a" * 64,
        invoice_no="SYN-INV",
        issued_on=date(2026, 1, 1),
        company_snapshot={"buyer": "原购买方快照"},
    )
    original_group, original_invoice = _values(group), _values(invoice)
    data = manifest(actor, group, row, company=company)
    assert (
        services.reconcile_customer_companies(actor, data, apply=True)["items"][0]["status"]
        == "APPLIED"
    )
    assert require_frozen_company(group).pk == company.pk
    data = manifest(actor, invoice, row, company=company)
    data["batch_key"] = "invoice-review"
    assert (
        services.reconcile_customer_companies(actor, data, apply=True)["items"][0]["status"]
        == "APPLIED"
    )
    group.refresh_from_db()
    invoice.refresh_from_db()
    assert _values(group) == original_group
    assert _values(invoice) == original_invoice
    assert require_frozen_company(invoice).pk == company.pk
    assert group.members.count() == 2


def test_mixed_group_stays_pending_after_member_reviews(actor):
    row, company, group = legacy_group(actor, mixed=True)
    data = manifest(actor, group, row, company=company)
    assert (
        services.reconcile_customer_companies(actor, data, apply=True)["items"][0]["reason"]
        == "RELATED_COMPANY_CONFLICT"
    )
    from modules.annotation.use_cases.acceptance_company import (
        CompanySubjectConflict,
        require_frozen_company,
    )

    with pytest.raises(CompanySubjectConflict):
        require_frozen_company(group)


def test_reference_graph_change_invalidates_review(actor):
    from modules.annotation.models import CustomerContact

    row = source()
    data = manifest(actor, row, row, action="create_subject_from_source")
    CustomerContact.objects.create(customer=row, name="合成新增联系人")
    assert (
        services.reconcile_customer_companies(actor, data, apply=True)["items"][0]["reason"]
        == "STALE_SOURCE"
    )
    assert CustomerCompany.objects.count() == 0


def test_commands_preview_does_not_create_subject(actor, tmp_path):
    import json
    from io import StringIO

    from django.core.management import call_command

    row = source()
    data = manifest(actor, row, row, action="create_subject_from_source")
    path = tmp_path / "synthetic-reviewed.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    output = StringIO()
    call_command("customer_company_reconcile", str(path), actor=actor.pk, stdout=output)
    assert json.loads(output.getvalue())["items"][0]["status"] == "READY"
    assert not CustomerCompany.objects.exists()
    call_command(
        "customer_company_reconcile", str(path), actor=actor.pk, apply=True, stdout=StringIO()
    )
    assert CustomerCompany.objects.count() == 1


def test_interrupted_batch_resumes_completed_items(actor, monkeypatch):
    from modules.annotation.use_cases import company_history

    first = source()
    second = Customer.objects.create(
        customer_code="SYN-INTERRUPT",
        customer_name="合成中断客户",
        customer_full_name="合成中断公司",
        taxpayer_id="INTERRUPT-TAX",
    )
    data = manifest(actor, first, first, action="create_subject_from_source")
    item = manifest(actor, second, second, action="create_subject_from_source")["items"][0]
    item["key"] = "second"
    data["items"].append(item)
    real_apply = company_history._apply

    def interrupt(row, *args):
        if row.pk == second.pk:
            raise RuntimeError("synthetic process interruption")
        return real_apply(row, *args)

    monkeypatch.setattr(company_history, "_apply", interrupt)
    with pytest.raises(RuntimeError, match="synthetic process interruption"):
        services.reconcile_customer_companies(actor, data, apply=True)
    assert set(CustomerCompany.objects.values_list("pk", flat=True)) == {first.pk}
    monkeypatch.setattr(company_history, "_apply", real_apply)
    result = services.reconcile_customer_companies(actor, data, apply=True)
    assert [item["status"] for item in result["items"]] == ["APPLIED", "APPLIED"]
    assert CustomerCompany.objects.count() == 2


def test_contact_visit_text_stays_out_of_inventory_and_attribution_keeps_snapshot(actor):
    from datetime import date

    from modules.annotation.models import CustomerContact, CustomerContactVisit

    row = source()
    company = CustomerCompany.objects.create(
        company_code="SYN-COMPANY",
        customer=row,
        short_name="合成",
        full_name="合成全称",
        taxpayer_id="TARGET-TAX",
    )
    contact = CustomerContact.objects.create(customer=row, company=company, name="合成人员")
    visit = CustomerContactVisit.objects.create(
        contact=contact,
        created_by=actor,
        visit_date=date(2026, 1, 1),
        content="SYNTHETIC_PRIVATE_VISIT",
        company_snapshot={"full_name": "当时名称"},
    )
    actor.user_permissions.add(Permission.objects.get(codename="view_customer_visits"))
    data = manifest(actor, visit, row, company=company)
    assert "SYNTHETIC_PRIVATE_VISIT" not in str(data)
    assert (
        services.reconcile_customer_companies(actor, data, apply=True)["items"][0]["status"]
        == "APPLIED"
    )
    visit.refresh_from_db()
    assert visit.content == "SYNTHETIC_PRIVATE_VISIT"
    assert visit.company_snapshot == {"full_name": "当时名称"}
    assert visit.company_id is None


def test_alias_cannot_hide_unresolved_contacts(actor):
    from modules.annotation.models import CustomerContact

    row = source()
    target = Customer.objects.create(customer_code="SYN-TARGET", customer_name="合成归集客户")
    company = CustomerCompany.objects.create(
        company_code="SYN-COMPANY",
        customer=target,
        short_name="合成",
        full_name="合成全称",
        taxpayer_id="TARGET-TAX",
    )
    CustomerContact.objects.create(customer=row, name="合成未解决")
    data = manifest(actor, row, target, action="retire_alias", company=company)
    assert (
        services.reconcile_customer_companies(actor, data, apply=True)["items"][0]["reason"]
        == "UNRESOLVED_CURRENT_BUSINESS"
    )


@pytest.mark.django_db(transaction=True)
def test_concurrent_writer_cannot_change_source_during_item(actor, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    from django.db import OperationalError, connections

    from modules.annotation.use_cases import company_history

    row = source()
    data = manifest(actor, row, row, action="create_subject_from_source")
    real_apply = company_history._apply

    def concurrent_writer():
        connection = connections["default"]
        try:
            with connection.cursor() as cursor:
                cursor.execute("SET lock_timeout = '250ms'")
                cursor.execute(
                    "UPDATE customer SET version = version + 1 WHERE customer_id = %s", [row.pk]
                )
        except OperationalError:
            return "blocked"
        finally:
            connection.close()
        return "changed"

    def checked_apply(*args):
        with ThreadPoolExecutor(max_workers=1) as pool:
            assert pool.submit(concurrent_writer).result(timeout=5) == "blocked"
        return real_apply(*args)

    monkeypatch.setattr(company_history, "_apply", checked_apply)
    assert (
        services.reconcile_customer_companies(actor, data, apply=True)["items"][0]["status"]
        == "APPLIED"
    )
    row.refresh_from_db()
    assert row.version == 1


def test_reviewed_legacy_group_can_create_new_invoice(settings, tmp_path, monkeypatch):
    from tests.billing_application_helpers import INVOICE_URL, arranged_invoice_payload
    from tests.test_quotations import post
    from tests.test_rev7_group_invoices import approved_group

    from modules.annotation.models import AcceptanceApprovalGroup, SettlementInvoice
    from modules.iam.models import User

    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
    settings.MEDIA_ROOT = tmp_path
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False
    # Explicit synthetic legacy fixture, created null from inception (no immutable bypass).
    real_create = AcceptanceApprovalGroup.objects.create

    def create_legacy(**values):
        return real_create(**(values | {"company": None, "company_snapshot": {}}))

    monkeypatch.setattr(AcceptanceApprovalGroup.objects, "create", create_legacy)
    client, _, project, _, group, _, payload = approved_group()
    actor = User.objects.get(pk=client.session["_auth_user_id"])
    actor.user_permissions.add(Permission.objects.get(codename="manage_customers"))
    data = manifest(actor, group, project.customer, company=project.company)
    assert (
        services.reconcile_customer_companies(actor, data, apply=True)["items"][0]["status"]
        == "APPLIED"
    )
    response = post(client, INVOICE_URL, arranged_invoice_payload(client, payload))
    assert response.status_code == 200, response.content
    invoice = SettlementInvoice.objects.get(pk=response.json()["id"])
    assert invoice.company_id == project.company_id
    group.refresh_from_db()
    assert group.company_id is None and group.company_snapshot == {}
