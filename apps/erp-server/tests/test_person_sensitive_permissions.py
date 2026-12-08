"""用真实的普通账号、人员范围和财务路由验证四项 HR 权限双向独立。"""

import pytest
from django.contrib.auth.models import Group, Permission

from granular_helpers import (
    activate_granular_permissions,
    attach_company_fixture,
    create_ready_actor,
    grant_operation,
)
from modules.hr import services as hr
from modules.hr.models import Person
from modules.iam.models import (
    BusinessPermissionCutover,
    FeishuIdentity,
    PermissionScope,
    RoleProfile,
)
from modules.iam.permission_catalog import business_permission_dependencies, catalog_items

pytestmark = pytest.mark.django_db
CODES = (
    "hr.view_person_salary",
    "hr.record_renewal_salary",
    "hr.view_person_bank_summary",
    "hr.view_person_bank_details",
)


def test_new_person_permissions_exist_without_automatic_grants():
    rows = Permission.objects.filter(
        content_type__app_label="hr",
        content_type__model="person",
        codename__in=[code.split(".")[1] for code in CODES],
    )
    assert rows.count() == 4
    assert not PermissionScope.objects.filter(permission__in=rows).exists()
    assert not RoleProfile.objects.filter(permissions__in=rows).exists()
    assert not Group.objects.filter(permissions__in=rows).exists()
    catalog = {row["code"]: row for row in catalog_items()}
    for code in CODES:
        assert catalog[code]["supported_scopes"] == [
            "self",
            "department",
            "department_tree",
            "departments",
            "people",
            "all",
        ]
        assert catalog[code]["integration_status"] == "integrated"
        assert catalog[code]["page_key"] == (
            "renewals" if code == "hr.record_renewal_salary" else "people"
        )
        assert "hr.view_people" in business_permission_dependencies(code)
        assert not set(CODES).intersection(business_permission_dependencies(code))


@pytest.mark.parametrize("code", CODES)
def test_field_and_directory_must_allow_the_same_employee(settings, code):
    activate_granular_permissions()
    actor, grantee = create_ready_actor(settings)
    company = attach_company_fixture(grantee)
    peer = Person.objects.create(
        name="合成员工", company=company, organization_id=grantee.organization_id
    )
    field = grant_operation(grantee, code, "people")
    field.people.add(peer)
    visible = grant_operation(grantee, "hr.view_people", "people")
    visible.people.add(grantee)
    assert not hr.can_access_person_sensitive_field(actor, peer.pk, code)
    assert not hr.can_access_person_sensitive_field(actor, grantee.pk, code)
    visible.people.add(peer)
    assert hr.can_access_person_sensitive_field(actor, peer.pk, code)
    denied = grant_operation(grantee, "hr.view_people", "people", effect="deny")
    denied.people.add(peer)
    assert not hr.can_access_person_sensitive_field(actor, peer.pk, code)
    denied.delete()
    field.delete()
    assert not hr.can_access_person_sensitive_field(actor, peer.pk, code)
    assert not hr.can_access_person_sensitive_field(actor, None, code)
    assert not hr.can_access_person_sensitive_field(actor, peer.pk, "hr.view_people")


def test_only_hr_person_permissions_do_not_open_finance_ledgers(settings, client):
    activate_granular_permissions()
    actor, person = create_ready_actor(settings)
    attach_company_fixture(person)
    for code in (*CODES, "hr.view_people", "iam.access_finance"):
        grant_operation(person, code)
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    assert client.get(f"/api/v1/hr/people/{person.pk}/bank-accounts").status_code == 200
    bank = "/api/v1/annotation-projects/bank-accounts"
    costs = "/api/v1/payroll/position-costs/summary/current"
    assert client.get(bank).status_code == 403
    assert client.get(costs).status_code == 403
    grant_operation(person, "annotation.view_bank_accounts")
    grant_operation(person, "payroll.view_current_position_costs")
    assert client.get(bank).status_code == 200
    assert client.get(costs).status_code == 200
    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "LEGACY"})
    for code in CODES:
        assert not hr.can_access_person_sensitive_field(actor, person.pk, code)
