"""Company ownership and safe project correction regressions."""

from uuid import uuid4

import pytest
from ninja.errors import HttpError

from modules.annotation import models
from modules.annotation.use_cases import customer_contacts as domain

from . import test_customer_contacts as foundation

contacts = foundation.contacts


def company(f, code="NEW1"):
    return models.CustomerCompany.objects.create(
        customer=f.customer, company_code=code, short_name=code, full_name=code, taxpayer_id=code
    )


def contact(f, subject, name="Same"):
    return domain.create_customer_contact(
        f.actor, {"company_id": subject.pk, "name": name, "idempotency_key": str(uuid4())}
    )


def test_company_scoped_names_and_basic_output(contacts):
    f = contacts
    first, second = company(f), company(f, "NEW2")
    row = contact(f, first)
    assert row["company_id"] == first.pk
    assert "taxpayer_id" not in row["company_snapshot"]
    assert contact(f, second)["id"] != row["id"]
    with pytest.raises(HttpError, match="同名"):
        contact(f, first)


def test_roles_require_selected_company_and_membership(contacts):
    f = contacts
    first, second = company(f), company(f, "NEW2")
    row = contact(f, first)
    with pytest.raises(HttpError):
        domain.validate_application_customer_fields(
            f.actor, f.customer.pk, {"customer_poc_ids": [row["id"]]}
        )
    with pytest.raises(HttpError):
        domain.validate_application_customer_fields(
            f.actor, f.customer.pk, {"company_id": second.pk, "customer_poc_ids": [row["id"]]}
        )
    fields = domain.validate_application_customer_fields(
        f.actor,
        f.customer.pk,
        {
            "company_id": first.pk,
            "customer_poc_ids": [row["id"], row["id"]],
            "resource_bp_ids": [row["id"]],
        },
    )
    assert fields["customer_poc_ids"] == [row["id"]]
    assert fields["company_snapshot"]["company_id"] == first.pk
    assert "taxpayer_id" not in fields["company_snapshot"]


def test_visit_freezes_basic_company_identity(contacts):
    f = contacts
    subject = company(f)
    row = contact(f, subject)
    saved = domain.create_customer_visit(
        f.actor,
        row["id"],
        {"visit_date": "2026-11-01", "content": "visit", "idempotency_key": str(uuid4())},
    )
    subject.short_name = "Renamed"
    subject.save()
    out = domain.customer_visits(f.actor, row["id"])["items"][0]
    assert out["company_snapshot"]["short_name"] == "NEW1"
    assert out["current_company_snapshot"]["short_name"] == "Renamed"
    assert out["id"] == saved["id"]
    assert "taxpayer_id" not in out["company_snapshot"]


def test_company_correction_clears_roles_with_history_and_version(contacts):
    f = contacts
    first, second = company(f), company(f, "NEW2")
    f.project.company = first
    f.project.save()
    row = contact(f, first)
    models.ProjectCustomerContact.objects.create(
        project=f.project, contact_id=row["id"], role="customer_poc"
    )
    result = domain.change_project_company(
        f.actor,
        f.project.pk,
        {"company_id": second.pk, "version": f.project.version, "reason": "录入更正"},
    )
    assert result["company_id"] == second.pk
    assert result["customer_poc_ids"] == []
    assert result["project_version"] == f.project.version + 1
    history = models.ProjectCustomerHistory.objects.get(project=f.project)
    assert history.before["company_id"] == first.pk
    assert history.after["company_id"] == second.pk
    with pytest.raises(HttpError, match="更新"):
        domain.change_project_company(
            f.actor,
            f.project.pk,
            {"company_id": first.pk, "version": f.project.version, "reason": "更正"},
        )


def test_legacy_unmapped_contact_cannot_create_new_visit(contacts):
    f = contacts
    legacy = models.CustomerContact.objects.create(customer=f.customer, name="Legacy")
    with pytest.raises(HttpError, match="主体"):
        domain.create_customer_visit(
            f.actor,
            legacy.pk,
            {"visit_date": "2026-11-01", "content": "visit", "idempotency_key": str(uuid4())},
        )


def batch(f, *, status="DRAFT"):
    return models.AcceptanceBatch.objects.create(
        project=f.project,
        sequence=1,
        title="Batch",
        delivery_scope="scope",
        amount=10,
        recorded_by=f.actor,
        status=status,
    )


@pytest.mark.parametrize("state", ["DRAFT", "SUBMITTED", "ACCEPTED", "VOIDED", "WITHDRAWN"])
def test_company_correction_blocks_live_or_unproven_acceptance(contacts, state):
    f = contacts
    target = company(f)
    acceptance = batch(f, status=state)
    with pytest.raises(HttpError, match=str(acceptance.pk)):
        domain.change_project_company(
            f.actor, f.project.pk, {"company_id": target.pk, "version": 1, "reason": "correction"}
        )
    f.project.refresh_from_db()
    assert f.project.company_id == f.company.pk
    assert not models.ProjectCustomerHistory.objects.exists()


@pytest.mark.parametrize("state,action", [("VOIDED", "VOID"), ("WITHDRAWN", "WITHDRAW")])
def test_verified_acceptance_correction_retains_fact_and_evidence(contacts, state, action):
    f = contacts
    target = company(f)
    acceptance = batch(f, status=state)
    event = models.AcceptanceEvent.objects.create(
        batch=acceptance, action=action, after={"status": state}, recorded_by=f.actor
    )
    result = domain.change_project_company(
        f.actor, f.project.pk, {"company_id": target.pk, "version": 1, "reason": "correction"}
    )
    assert result["company_id"] == target.pk
    history = models.ProjectCustomerHistory.objects.get(project=f.project)
    assert history.after["correction_evidence"]["acceptances"] == [
        {"id": acceptance.pk, "event_id": event.pk, "status": state}
    ]
    acceptance.refresh_from_db()
    assert acceptance.status == state
    assert acceptance.events.count() == 1


def test_correction_only_account_discovers_thin_project_without_roles(contacts):
    from tests.granular_helpers import activate_granular_permissions, grant_operation

    f = contacts
    activate_granular_permissions()
    grant_operation(f.person, "annotation.change_project_company")
    row = contact(f, f.company)
    models.ProjectCustomerContact.objects.create(
        project=f.project, contact_id=row["id"], role="customer_poc"
    )
    page = domain.customer_projects(f.pm, customer_id=f.customer.pk, company_id=f.company.pk)
    assert page["count"] == 1
    out = page["items"][0]
    assert out["can_change_company"]
    assert out["customer_poc_ids"] == []
    assert out["customer_type"] is None
    assert "taxpayer_id" not in out["company_snapshot"]


def test_company_options_allow_authorized_draft_customer_switch(contacts):
    from modules.annotation.use_cases.customer_companies import customer_company_options

    f = contacts
    app = models.ProjectInitiationRequest.objects.create(
        actor=f.actor,
        responsible_pm=f.person,
        requirement=f.project.requirement,
        status="EDITING",
        snapshot={"customer_id": f.customer.pk},
    )
    options = customer_company_options(f.actor, customer_id=f.other.pk, application_id=app.pk)
    assert [row["company_id"] for row in options["items"]] == [f.other_company.pk]


def test_company_scoped_candidates_and_filters(contacts):
    f = contacts
    first = contact(f, f.company, "first")
    second_company = company(f)
    contact(f, second_company, "second")
    options = domain.customer_contact_options(
        f.actor, customer_id=f.customer.pk, company_id=f.company.pk, project_id=f.project.pk
    )
    assert options["items"] == [{"id": first["id"], "name": "first"}]
    assert domain.customer_contacts(f.actor, company_id=second_company.pk)["count"] == 1
    with pytest.raises(HttpError, match="主体"):
        domain.customer_contact_options(
            f.actor,
            customer_id=f.customer.pk,
            company_id=second_company.pk,
            project_id=f.project.pk,
        )
    with pytest.raises(HttpError, match="客户"):
        domain.customer_contacts(f.actor, customer_id=f.other.pk, company_id=f.company.pk)


def test_inactive_company_contacts_remain_maintainable(contacts):
    f = contacts
    f.company.status = "INACTIVE"
    f.company.save()
    row = contact(f, f.company)
    updated = domain.update_customer_contact(
        f.actor, row["id"], {"company_id": f.company.pk, "version": 1, "name": "Renamed"}
    )
    assert updated["company_snapshot"]["status"] == "INACTIVE"
    assert updated["name"] == "Renamed"


def test_new_entry_company_selector_rejects_general_project_reader(contacts):
    from django.core.exceptions import PermissionDenied
    from tests.granular_helpers import activate_granular_permissions, grant_operation

    from modules.annotation.use_cases.customer_companies import customer_company_options

    f = contacts
    activate_granular_permissions()
    grant_operation(f.person, "annotation.view_project", "all")
    with pytest.raises(PermissionDenied):
        customer_company_options(f.pm, customer_id=f.other.pk, for_application=True)


def test_company_correction_requires_dedicated_permission_and_strict_payload(contacts):
    from django.core.exceptions import PermissionDenied
    from tests.granular_helpers import activate_granular_permissions, grant_operation

    f = contacts
    activate_granular_permissions()
    grant_operation(f.person, "annotation.view_project", "self")
    grant_operation(f.person, "annotation.edit_project_basics", "self")
    with pytest.raises(PermissionDenied):
        domain.change_project_company(
            f.pm, f.project.pk, {"company_id": None, "version": 1, "reason": "clear"}
        )
    for extra in [{"customer_type": "RESELL"}, {"correction_completed": True}]:
        with pytest.raises(HttpError):
            domain.change_project_company(
                f.actor,
                f.project.pk,
                {"company_id": None, "version": 1, "reason": "clear", **extra},
            )
    with pytest.raises(HttpError):
        domain.update_project_customer_information(
            f.actor, f.project.pk, {"version": 0, "company_id": None}
        )


def test_company_correction_invoice_reversal_requires_persisted_evidence(contacts):
    f = contacts
    target = company(f)
    invoice = models.SettlementInvoice.objects.create(
        project=f.project,
        amount=10,
        actor=f.actor,
        evidence_url="https://example.com/invoice",
        idempotency_key="invoice",
        request_hash="hash",
        invoice_no="INV001",
        issued_on="2026-11-01",
        status="REVERSED",
    )
    with pytest.raises(HttpError, match=f"发票记录 {invoice.pk}"):
        domain.change_project_company(
            f.actor, f.project.pk, {"company_id": target.pk, "version": 1, "reason": "correction"}
        )
    from django.utils import timezone

    invoice.reversed_by = f.actor
    invoice.reversed_at = timezone.now()
    invoice.reversal_evidence_url = "https://example.com/reversal"
    invoice.save()
    result = domain.change_project_company(
        f.actor, f.project.pk, {"company_id": target.pk, "version": 1, "reason": "correction"}
    )
    assert result["company_id"] == target.pk
    assert (
        models.ProjectCustomerHistory.objects.get(project=f.project).after["correction_evidence"][
            "invoices"
        ][0]["id"]
        == invoice.pk
    )


def test_dedicated_company_http_route_masks_roles_and_rejects_forged_payload(contacts, client):
    from tests.granular_helpers import activate_granular_permissions, grant_operation

    from modules.iam.models import FeishuIdentity

    f = contacts
    activate_granular_permissions()
    grant_operation(f.person, "annotation.change_project_company")
    row = contact(f, f.company)
    models.ProjectCustomerContact.objects.create(
        project=f.project, contact_id=row["id"], role="customer_poc"
    )
    client.force_login(f.pm)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=f.pm).pk
    session["iam_auth_version"] = f.pm.auth_version
    session.save()
    url = f"/api/v1/annotation-projects/projects/{f.project.pk}/company"
    response = client.get(url)
    assert response.status_code == 200, response.content
    assert response.json()["customer_poc"] == []
    assert response.json()["can_change_company"]
    assert "taxpayer_id" not in response.json()["company_snapshot"]
    response = client.patch(
        url,
        {"company_id": None, "version": 1, "reason": "clear", "customer_type": "DIRECT"},
        content_type="application/json",
    )
    assert response.status_code == 422, response.content
    response = client.patch(
        url, {"company_id": None, "version": 1, "reason": "clear"}, content_type="application/json"
    )
    assert response.status_code == 200, response.content
    assert response.json()["company_id"] is None
    assert response.json()["customer_poc"] == []
    assert response.json()["project_version"] == 2
    denied = client.get(f"/api/v1/annotation-projects/projects/{f.project.pk}/customer-information")
    assert denied.status_code == 403


def test_role_edit_invalidates_open_company_correction_version(contacts):
    f = contacts
    row = contact(f, f.company)
    result = domain.update_project_customer_information(
        f.actor, f.project.pk, {"version": 0, "customer_poc_ids": [row["id"]]}
    )
    assert result["project_version"] == 2
    with pytest.raises(HttpError, match="更新"):
        domain.change_project_company(
            f.actor, f.project.pk, {"company_id": None, "version": 1, "reason": "stale"}
        )
