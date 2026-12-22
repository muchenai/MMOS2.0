"""在职判断统一口径（WP 1.2 / P1-01）与改工号临时闸门（WP 1.13 / P1-03）。"""

import pytest
from ninja.errors import HttpError

from modules.annotation import services as annotation
from modules.approval import services as approval
from modules.hr import services as hr
from modules.hr.models import Person
from modules.iam.models import FeishuIdentity, LoginGrant, User


def person(employee_no, name, *, status="ACTIVE", employment_status=None):
    return Person.objects.create(
        employee_no=employee_no, name=name, status=status, employment_status=employment_status
    )


@pytest.mark.django_db
def test_current_employee_query_matches_the_instance_predicate():
    people = [
        person("SYN-A1", "合成默认"),
        person("SYN-A2", "合成在职", employment_status="EMPLOYED"),
        person("SYN-A3", "合成离职中", employment_status="LEAVING"),
        person("SYN-A4", "合成审批离职", employment_status="LEFT"),
        person("SYN-A5", "合成停用", status="INACTIVE"),
    ]
    for allow_leaving in (False, True):
        matched = set(
            Person.objects.filter(hr.current_employee_q(allow_leaving=allow_leaving)).values_list(
                "pk", flat=True
            )
        )
        expected = {p.pk for p in people if hr.is_current_employee(p, allow_leaving=allow_leaving)}
        assert matched == expected
        assert people[3].pk not in matched


@pytest.mark.django_db
def test_people_who_left_by_approval_are_not_offered_as_candidates():
    admin = User.objects.create(username="current-employee-picker-admin", is_superuser=True)
    stays = person("SYN-B1", "合成候选在职")
    left = person("SYN-B2", "合成候选离职", employment_status="LEFT")

    routing = approval.project_routing_options(admin, kind="person", search="合成候选")
    assert {row["id"] for row in routing["items"]} == {stays.pk}
    assert routing["count"] == 1

    catalog = annotation.options(admin, "people", search="合成候选")
    assert {row["id"] for row in catalog["items"]} == {stays.pk}
    assert left.pk not in {row["id"] for row in catalog["items"]}


def grant(employee_no, *, active=True):
    user = User.objects.create(username=f"grant-{employee_no}-{active}")
    return LoginGrant.objects.create(
        user=user,
        tenant_key="synthetic-tenant",
        employee_no=employee_no,
        display_name="合成授权",
        is_active=active,
    )


@pytest.mark.django_db
@pytest.mark.parametrize("reference", ["login_grant", "feishu_identity"])
def test_employee_number_referenced_elsewhere_cannot_be_changed_directly(reference):
    admin = User.objects.create(username=f"renumber-admin-{reference}", is_superuser=True)
    target = person("SYN-C1", "合成改号")
    if reference == "login_grant":
        grant("SYN-C1")
        label = "登录授权"
    else:
        FeishuIdentity.objects.create(
            user=User.objects.create(username="identity-SYN-C1"),
            app_id="synthetic-app",
            tenant_key="synthetic-tenant",
            open_id="ou_synthetic_c1",
            employee_no="SYN-C1",
        )
        label = "飞书登录身份"
    with pytest.raises(HttpError) as error:
        hr.save_person(admin, {"employee_no": "SYN-C2"}, person_id=target.pk)
    assert error.value.status_code == 409
    assert label in str(error.value)
    target.refresh_from_db()
    assert target.employee_no == "SYN-C1"


@pytest.mark.django_db
def test_unreferenced_employee_number_can_still_be_corrected():
    admin = User.objects.create(username="renumber-admin-free", is_superuser=True)
    target = person("SYN-D1", "合成可改号")
    grant("SYN-D1", active=False)
    hr.save_person(admin, {"employee_no": "SYN-D2"}, person_id=target.pk)
    target.refresh_from_db()
    assert target.employee_no == "SYN-D2"
