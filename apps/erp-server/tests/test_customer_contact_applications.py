import pytest
from tests.test_project_review import _submitted_application, settings_override  # noqa: F401

from modules.annotation.models import (
    Customer,
    CustomerCompany,
    CustomerContact,
    ProjectCustomerContact,
    ProjectInitiationRequest,
)

pytestmark = pytest.mark.django_db


def test_application_contacts_validate_freeze_and_initialize_on_approval():
    pmo, pm, application_id, _ = _submitted_application()
    application = ProjectInitiationRequest.objects.get(pk=application_id)
    customer = Customer.objects.get(pk=application.snapshot["customer_id"])
    customer.status = "INACTIVE"
    customer.save(update_fields=["status"])
    company = CustomerCompany.objects.create(
        customer=customer,
        company_code="AP1",
        short_name="AP1",
        full_name="AP1",
        taxpayer_id="AP1",
        status="INACTIVE",
    )
    contact = CustomerContact.objects.create(customer=customer, company=company, name="原姓名")
    other = Customer.objects.create(customer_code="OTHER", customer_name="其他客户")
    foreign = CustomerContact.objects.create(customer=other, name="其他联系人")
    application.status = "RETURNED"
    application.save(update_fields=["status"])
    url = f"/api/v1/annotation-projects/applications/{application_id}"
    response = pm.patch(
        url,
        {"version": application.version, "customer_poc_ids": [foreign.pk]},
        content_type="application/json",
    )
    assert response.status_code == 422
    response = pm.patch(
        url,
        {
            "version": application.version,
            "company_id": company.pk,
            "customer_type": "DIRECT",
            "customer_poc_ids": [contact.pk, contact.pk],
            "resource_bp_ids": [contact.pk],
        },
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    assert response.json()["snapshot"]["customer_poc_ids"] == [contact.pk]
    response = pm.post(
        url + "/submit", {"version": response.json()["version"]}, content_type="application/json"
    )
    assert response.status_code == 200, response.content
    response = pmo.post(
        url + "/review",
        {"version": response.json()["version"], "decision": "APPROVE"},
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    application.refresh_from_db()
    assert application.project.company_id == company.pk
    assert application.snapshot["company_id"] == company.pk
    assert "taxpayer_id" not in application.snapshot["company_snapshot"]
    assert application.snapshot["customer_poc"] == [{"id": contact.pk, "name": "原姓名"}]
    assert ProjectCustomerContact.objects.filter(project_id=application.project_id).count() == 2
    contact.name = "新姓名"
    contact.save(update_fields=["name"])
    detail = pmo.get(f"/api/v1/annotation-projects/projects/{application.project_id}")
    assert detail.status_code == 200, detail.content
    assert detail.json()["customer_poc"] == [{"id": contact.pk, "name": "新姓名"}]
    application.refresh_from_db()
    assert application.snapshot["customer_poc"][0]["name"] == "原姓名"


def test_legacy_contact_capabilities_require_the_corresponding_view(settings):
    from tests.granular_helpers import create_ready_actor, grant_operation

    from modules.annotation.services import capabilities

    actor, person = create_ready_actor(settings, suffix="contact-capability-dependencies")
    grant_operation(person, "annotation.manage_customer_contacts", "all")
    grant_operation(person, "annotation.manage_customer_visits", "all")
    result = capabilities(actor)["operations"]
    assert not result["annotation.manage_customer_contacts"]
    assert not result["annotation.manage_customer_visits"]
    grant_operation(person, "annotation.view_customer_contacts", "all")
    grant_operation(person, "annotation.view_customer_visits", "all")
    result = capabilities(actor)["operations"]
    assert result["annotation.manage_customer_contacts"]
    assert result["annotation.manage_customer_visits"]


def test_retired_customer_manager_hidden_in_old_nested_snapshots_without_mutation():
    from modules.annotation.use_cases.applications import _customer_snapshot_response

    stored = {"snapshot": {"customer_manager": "历史对接人", "customer_id": 1}}
    assert _customer_snapshot_response(stored) == {"snapshot": {"customer_id": 1}}
    assert stored["snapshot"]["customer_manager"] == "历史对接人"
