"""公司任职查询：资格、选项范围、不可变历史，不回退部门职位模型。"""

from datetime import timedelta

import pytest
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.utils import timezone
from tests.granular_helpers import create_ready_actor, grant_operation

from modules.hr import services
from modules.hr.models import EmploymentAssignment, Person
from modules.iam import services as iam

from . import test_company_assignment as assignment_tests

change = assignment_tests.change
_roster = pytest.fixture(name="roster")(assignment_tests.roster.__wrapped__)

pytestmark = pytest.mark.django_db


def qualification(person):
    assert callable(getattr(iam, "company_assignment_qualification", None)), "缺少公司任职资格服务"
    return iam.company_assignment_qualification(person.pk)


def test_company_position_is_eligible_without_department_ownership(roster):
    change(roster)
    assert qualification(roster.person) == "VALID"
    roster.position.organization = roster.second  # 历史列不参与公司职位判断。
    roster.position.save(update_fields=["organization"])
    assert qualification(roster.person) == "VALID"


@pytest.mark.parametrize(
    "kind,want",
    [
        ("company", "STRUCTURE_INVALID"),
        ("department", "STRUCTURE_INVALID"),
        ("position", "STRUCTURE_INVALID"),
        ("projection", "PROJECTION_CONFLICT"),
        ("left", "PERSON_INELIGIBLE"),
        ("future", "NO_CURRENT_ASSIGNMENT"),
    ],
)
def test_qualification_fails_closed(roster, kind, want):
    r = roster
    row = change(r)
    if kind in {"company", "department", "position"}:
        obj = {"company": r.company, "department": r.first, "position": r.position}[kind]
        obj.status = "INACTIVE"
        # This case exercises an unconfirmed stop, not a preserved assignment.
        obj.assignment_access_preserved = False
        obj.save(update_fields=["status", "assignment_access_preserved"])
    elif kind == "projection":
        Person.objects.filter(pk=r.person.pk).update(manager_id=None)
    elif kind == "left":
        Person.objects.filter(pk=r.person.pk).update(employment_status="LEFT")
    else:
        row.effective_from = timezone.localdate() + timedelta(days=1)
        row.save(update_fields=["effective_from"])
    assert qualification(r.person) == want


def test_null_company_does_not_fall_back_to_old_department_position(roster):
    r = roster
    change(r)
    Person.objects.filter(pk=r.person.pk).update(company_id=None)
    assert qualification(r.person) == "COMPANY_UNCONFIRMED"


def test_optional_position_does_not_invalidate_department_assignment(roster):
    change(roster, position_id=None, manager_id=None)
    assert qualification(roster.person) == "VALID"


def test_query_history_uses_snapshot_not_current_names(roster):
    r = roster
    first = change(r)
    r.first.organization_name = "新部门名"
    r.first.save(update_fields=["organization_name"])
    change(r, department_id=r.second.pk, expected_version=1, idempotency_key="later")
    assert callable(getattr(services, "assignment_history", None)), "缺少历史快照查询"
    rows = services.assignment_history(r.actor, r.person.pk)["items"]
    assert [row["assignment_id"] for row in rows] == [first.pk + 1, first.pk]
    assert rows[1]["department_name_snapshot"] == "数据部"
    assert rows[1]["position_name_snapshot"] == "标注专员"
    assert rows[1]["company_id"] == r.company.pk
    assert rows[1]["manager_id"] == r.manager.pk


def test_unknown_historical_names_remain_unknown(roster):
    r = roster
    first = change(r)
    EmploymentAssignment.objects.filter(pk=first.pk).update(
        department_name_snapshot=None, position_name_snapshot=None
    )
    assert callable(getattr(services, "assignment_history", None)), "缺少历史快照查询"
    row = services.assignment_history(r.actor, r.person.pk)["items"][0]
    assert row["department_name_snapshot"] is None and row["position_name_snapshot"] is None
    assert row["department_id"] == r.first.pk and row["position_id"] == r.position.pk


def test_options_are_company_wide_searchable_and_do_not_include_invalid_people(roster):
    r = roster
    Person.objects.create(
        employee_no="LEFT", name="离职主管", company=r.company, employment_status="LEFT"
    )
    Person.objects.create(
        employee_no="OUT", name="外部主管", company=r.company, person_type="EXTERNAL"
    )
    assert callable(getattr(services, "assignment_options", None)), "缺少公司任职选项"
    result = services.assignment_options(r.actor, r.person.pk, search="标注")
    assert [item["id"] for item in result["positions"]] == [r.position.pk]
    assert result["positions"][0]["code"] == r.position.position_code
    assert result["managers"] == []
    managers = services.assignment_options(r.actor, r.person.pk)["managers"]
    assert [item["id"] for item in managers] == [r.manager.pk]
    assert managers[0]["employee_no"] == "E-2"


def test_history_and_options_obey_object_permissions_and_live_revocation(roster, settings):
    r = roster
    actor, person = create_ready_actor(settings, suffix="query-owner")
    granted = grant_operation(person, "hr.view_assignment_history", scope="self")
    grant_operation(person, "hr.change_primary_assignment", scope="self")
    assert callable(getattr(services, "assignment_history", None)), "缺少历史快照查询"
    with pytest.raises(Http404):
        services.assignment_history(actor, r.person.pk)
    with pytest.raises(PermissionDenied):
        services.assignment_options(actor, r.person.pk)
    # P2 已注册本人历史读取，但任职写选项仍不接受 self 授权。
    assert len(services.assignment_history(actor, person.pk)["items"]) == 1
    granted.scope = "all"
    granted.save(update_fields=["scope"])
    services.assignment_history(actor, person.pk)
    granted.is_active = False
    granted.save(update_fields=["is_active"])
    with pytest.raises(PermissionDenied):
        services.assignment_history(actor, person.pk)


def test_options_reject_manager_cycles_and_disconnected_departments(roster):
    r = roster
    r.manager.manager = r.person
    r.manager.save(update_fields=["manager"])
    r.second.parent = None
    r.second.save(update_fields=["parent"])
    assert callable(getattr(services, "assignment_options", None)), "缺少公司任职选项"
    result = services.assignment_options(r.actor, r.person.pk)
    assert result["managers"] == []
    assert [item["id"] for item in result["departments"]] == [r.first.pk]


def test_history_and_options_match_declared_dtos(roster):
    from modules.hr.schemas import CompanyAssignmentHistoryPage, CompanyAssignmentOptions

    r = roster
    change(r)
    history = CompanyAssignmentHistoryPage.model_validate(
        services.assignment_history(r.actor, r.person.pk)
    )
    options = CompanyAssignmentOptions.model_validate(
        services.assignment_options(r.actor, r.person.pk, search="E-2")
    )
    assert history.items[0].manager_name_snapshot == "主管"
    assert options.managers[0].employee_no == "E-2"


@pytest.mark.parametrize("limit", [0, 101, True, "1"])
def test_options_reject_invalid_bounds(roster, limit):
    from ninja.errors import HttpError

    with pytest.raises(HttpError) as caught:
        services.assignment_options(roster.actor, roster.person.pk, limit=limit)
    assert caught.value.status_code == 422
