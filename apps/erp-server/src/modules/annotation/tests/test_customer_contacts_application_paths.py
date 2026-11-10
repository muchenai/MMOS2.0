"""Customer snapshots follow both child project approval paths."""

from uuid import uuid4

import pytest

from modules.annotation import models, services

from . import test_rev7_subprojects as foundation

review_fixture = foundation.review_fixture
subproject_fixture = foundation.subproject_fixture
rev7 = foundation.rev7

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("direct", [False, True])
def test_child_contact_lists_freeze_on_both_effective_paths(rev7, direct):
    f = rev7
    if not direct:
        foundation.pm_only(f)
    company = models.CustomerCompany.objects.create(
        customer=f.customer,
        company_code="CH1",
        short_name="CH1",
        full_name="CH1",
        taxpayer_id="CH1",
    )
    contacts = [
        models.CustomerContact.objects.create(
            customer=f.customer, company=company, name=f"联系人{i}"
        )
        for i in range(3)
    ]
    ids = [row.pk for row in contacts]
    draft = f.save(
        project_name="联系人子项目",
        quotation=None,
        project_fields={
            "company_id": company.pk,
            "customer_type": "RESELL",
            "customer_poc_ids": ids,
            "customer_pm_ids": [ids[0]],
            "resource_bp_ids": ids,
        },
    )
    assert draft["snapshot"]["customer_poc_ids"] == ids
    contacts[0].name = "审核前更正"
    contacts[0].save(update_fields=["name"])
    if direct:
        command = {"version": draft["version"], "idempotency_key": str(uuid4())}
        result = services.direct_initiate_subproject_application(f.creator, draft["id"], command)
        replay = services.direct_initiate_subproject_application(f.creator, draft["id"], command)
        assert replay["project_id"] == result["project_id"]
    else:
        result = f.approve(f.submit(draft))
    application = models.ProjectInitiationRequest.objects.get(pk=draft["id"])
    assert application.snapshot["customer_poc"][0]["name"] == "审核前更正"
    assert application.snapshot["customer_poc_ids"] == ids
    profile = models.ProjectCustomerProfile.objects.get(project_id=result["project_id"])
    assert profile.customer_type == "RESELL"
    assert (
        models.ProjectCustomerContact.objects.filter(project_id=result["project_id"]).count() == 7
    )
    assert (
        models.ProjectCustomerHistory.objects.filter(project_id=result["project_id"]).count() == 1
    )


def test_child_customer_switch_candidates_validate_full_saved_selection(rev7):
    from ninja.errors import HttpError

    f = rev7
    company = models.CustomerCompany.objects.create(
        customer=f.customer,
        company_code="CH1",
        short_name="CH1",
        full_name="CH1",
        taxpayer_id="CH1",
    )
    contact = models.CustomerContact.objects.create(
        customer=f.customer, company=company, name="原客户联系人"
    )
    draft = f.save(
        project_name="换客户子项目",
        quotation=None,
        project_fields={"company_id": company.pk, "customer_poc_ids": [contact.pk]},
    )
    other = models.Customer.objects.create(
        customer_code="CONTACT-OTHER", customer_name="新客户", project_prefix="CONTACTOTHER"
    )
    other_company = models.CustomerCompany.objects.create(
        customer=other, company_code="CH2", short_name="CH2", full_name="CH2", taxpayer_id="CH2"
    )
    other_contact = models.CustomerContact.objects.create(
        customer=other, company=other_company, name="新客户联系人"
    )
    candidates = services.customer_contact_options(
        f.creator, customer_id=other.pk, company_id=other_company.pk, application_id=draft["id"]
    )
    assert candidates["items"] == [{"id": other_contact.pk, "name": other_contact.name}]
    data = {
        "application_id": draft["id"],
        "version": draft["version"],
        "idempotency_key": str(uuid4()),
        "project_name": "换客户子项目",
        "quotation": None,
    }
    with pytest.raises(HttpError):
        f.save(**data, project_fields={"customer_id": other.pk})
    changed = f.save(
        **data,
        project_fields={
            "customer_id": other.pk,
            "company_id": other_company.pk,
            "customer_poc_ids": [other_contact.pk],
        },
    )
    assert changed["snapshot"]["customer_id"] == other.pk
    assert changed["snapshot"]["customer_poc_ids"] == [other_contact.pk]
