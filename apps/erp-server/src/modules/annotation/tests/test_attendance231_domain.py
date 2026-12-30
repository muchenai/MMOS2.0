from datetime import UTC, date
from types import SimpleNamespace

import pytest
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from tests.granular_helpers import (
    activate_granular_permissions,
    create_ready_actor,
    grant_operation,
)

from modules.annotation import models
from modules.integration import services as integration


def test_pm_month_domain_is_registered():
    for name in (
        "AttendanceMonth",
        "AttendanceResponsibility",
        "AttendanceMonthChange",
        "AttendanceMonthRow",
        "AttendanceMonthEffective",
        "AttendanceDuplicateReview",
    ):
        assert getattr(models, name, None) is not None, name


@pytest.fixture
def domain_fixture(db, settings):
    activate_granular_permissions()
    actor, pm = create_ready_actor(settings, suffix="month-owner")
    pa_actor, pa = create_ready_actor(settings, suffix="month-pa")
    other_actor, other = create_ready_actor(settings, suffix="month-other")
    for person in (pm, pa, other):
        grant_operation(person, "annotation.view_monthly_attendance", "self")
        grant_operation(person, "annotation.submit_monthly_attendance", "self")
    customer = models.Customer.objects.create(
        customer_code="MONTH-C", customer_name="Month Customer"
    )
    project = models.Project.objects.create(
        project_code="MONTH-P", project_name="Month Project", customer=customer, pm=pm
    )
    second = models.Project.objects.create(
        project_code="MONTH-2", project_name="Second Project", customer=customer, pm=pm
    )
    project.role_assignments.create(person=pa, role="PA")
    month = models.AttendanceMonth.objects.create(owner_pm=pm, month=date(2026, 11, 1))
    return SimpleNamespace(
        actor=actor,
        pm=pm,
        pa_actor=pa_actor,
        pa=pa,
        other_actor=other_actor,
        other=other,
        project=project,
        second=second,
        month=month,
    )


def test_pa_target_intersection_does_not_expand_to_other_pm_projects(domain_fixture):
    from modules.annotation.attendance_month_access import authorized_targets

    f = domain_fixture
    _, _, targets = authorized_targets(f.pa_actor, f.pm.pk, f.month.month, submit=True)
    assert set(targets) == {("PROJECT", f.project.pk)}
    grant_operation(f.pa, "annotation.submit_monthly_attendance", "all")
    assert set(authorized_targets(f.pa_actor, f.pm.pk, f.month.month, submit=True)[2]) == set(
        targets
    )
    assert authorized_targets(f.actor, f.other.pk, f.month.month, submit=True)[2] == {}


def test_explicit_historical_pm_and_department_delegate_are_target_specific(domain_fixture):
    from modules.annotation.attendance_month_access import authorized_targets

    f = domain_fixture
    models.AttendanceResponsibility.objects.create(
        owner_pm=f.other, project=f.project, from_month=f.month.month
    )
    department = models.AttendanceResponsibility.objects.create(
        owner_pm=f.other, department=f.other.organization, from_month=f.month.month
    )
    department.pa_delegates.add(f.pa)
    assert set(authorized_targets(f.other_actor, f.other.pk, f.month.month, submit=True)[2]) == {
        ("PROJECT", f.project.pk),
        ("DEPARTMENT", f.other.organization_id),
    }
    assert set(authorized_targets(f.pa_actor, f.other.pk, f.month.month, submit=True)[2]) == {
        ("PROJECT", f.project.pk),
        ("DEPARTMENT", f.other.organization_id),
    }
    department.pa_delegates.clear()
    assert ("DEPARTMENT", f.other.organization_id) not in authorized_targets(
        f.pa_actor, f.other.pk, f.month.month, submit=True
    )[2]


def test_month_and_scope_database_invariants(domain_fixture):
    f = domain_fixture
    with pytest.raises(IntegrityError), transaction.atomic():
        models.AttendanceMonth.objects.create(owner_pm=f.pm, month=f.month.month)
    with pytest.raises(IntegrityError), transaction.atomic():
        models.AttendanceResponsibility.objects.create(owner_pm=f.pm, from_month=f.month.month)
    other = models.AttendanceMonth.objects.create(owner_pm=f.other, month=f.month.month)
    assert other.pk != f.month.pk


def test_global_summary_permission_is_independent(domain_fixture):
    from modules.annotation.attendance_month_access import VIEW_SUMMARY, require_operation

    f = domain_fixture
    grant_operation(f.pm, "annotation.view_monthly_attendance", "all")
    with pytest.raises(PermissionDenied):
        require_operation(f.actor, VIEW_SUMMARY)
    grant_operation(f.pm, VIEW_SUMMARY)
    assert require_operation(f.actor, VIEW_SUMMARY).pk == f.actor.pk


@pytest.fixture
def effective_factory(domain_fixture):
    from uuid import uuid4

    from django.utils import timezone

    f = domain_fixture

    def create(*, owner=None, project=None, department=None, days="5", salary="999", person=None):
        owner, person = owner or f.pm, person or f.pa
        target = (
            dict(project=project or f.project)
            if department is None
            else dict(department=department)
        )
        month, _ = models.AttendanceMonth.objects.get_or_create(owner_pm=owner, month=f.month.month)
        change = models.AttendanceMonthChange.objects.create(
            month=month,
            actor=f.actor,
            submitted_at=timezone.now(),
            idempotency_key=uuid4(),
            status="APPLIED",
        )
        values = dict(attendance_days=days, wage_days=salary)
        row = models.AttendanceMonthRow.objects.create(
            change=change, ordinal=1, person=person, values=values, **target
        )
        return models.AttendanceMonthEffective.objects.create(
            month=month,
            person=person,
            row=row,
            values=values,
            effective_at=timezone.now(),
            submitted_at=change.submitted_at,
            **target,
        )

    return create


def test_effective_filters_apply_before_pagination_and_preserve_scope(
    domain_fixture, effective_factory
):
    from modules.annotation.attendance_month_queries import month_effective

    f = domain_fixture
    models.AttendanceResponsibility.objects.create(
        owner_pm=f.pm, department=f.pm.organization, from_month=f.month.month
    )
    first = effective_factory()
    second = effective_factory(project=f.second)
    department = effective_factory(department=f.pm.organization, person=f.pm)
    for params, expected in [
        ({"search": "Second"}, [second.pk]),
        ({"search": f.pm.employee_no, "target_type": "DEPARTMENT"}, [department.pk]),
        (
            {"search": "Month Project", "target_type": "PROJECT", "offset": 0, "limit": 1},
            [first.pk],
        ),
        ({"search": "no-matching-employee"}, []),
    ]:
        result = month_effective(f.actor, f.month.pk, params)
        assert [item["id"] for item in result["items"]] == expected
        assert result["total"] == len(expected)
    result = month_effective(f.pa_actor, f.month.pk, {"search": "Second"})
    assert result == {"items": [], "total": 0}
    result = month_effective(
        f.actor, f.month.pk, {"target_type": "PROJECT", "limit": 1, "offset": 1}
    )
    assert result["total"] == 2
    assert [item["id"] for item in result["items"]] == [second.pk]


def test_summary_uses_days_across_pm_retains_missing_and_duplicate(
    domain_fixture, effective_factory
):
    from modules.annotation.attendance_month_queries import month_summary

    f = domain_fixture
    effective_factory(days="5")
    effective_factory(project=f.second, days="10")
    effective_factory(owner=f.other, days="5")
    effective_factory(department=f.pm.organization, days=None)
    grant_operation(f.pm, "annotation.view_attendance_month_summary")
    grant_operation(f.pm, "annotation.view_monthly_attendance", "all")
    result = month_summary(f.actor, dict(month="2026-11"))
    assert result["scope"] == "GLOBAL"
    owners = result["items"][0].pop("owners")
    assert {row["owner_pm_id"]: row["total_days"] for row in owners} == {
        f.pm.pk: "15",
        f.other.pk: "5",
    }
    assert result["items"] == [
        dict(
            person_id=f.pa.pk,
            name=f.pa.name,
            employee_no=f.pa.employee_no,
            project_days="20",
            department_days=None,
            total_days="20",
            missing_count=1,
            duplicate_count=1,
        )
    ]
    models.AttendanceMonthEffective.objects.update(values=dict(attendance_days="5", wage_days="0"))
    assert month_summary(f.actor, dict(month="2026-11"))["items"][0]["total_days"] == "20"


def test_self_summary_never_exposes_other_pm_and_removed_rows(domain_fixture, effective_factory):
    from modules.annotation.attendance_month_queries import month_summary

    f = domain_fixture
    effective_factory(days="5")
    other = effective_factory(owner=f.other, days="20")
    removed = effective_factory(project=f.second, days="10")
    removed.is_removed = True
    removed.save()
    own = month_summary(f.actor, dict(month="2026-11", owner_pm_id=f.pm.pk))
    assert own["items"][0]["total_days"] == "5"
    assert own["items"][0]["duplicate_count"] == 0
    assert (
        month_summary(f.actor, dict(month="2026-11", owner_pm_id=other.month.owner_pm_id))["items"]
        == []
    )


def test_effective_key_excludes_role_and_requires_exactly_one_target(
    domain_fixture, effective_factory
):
    f = domain_fixture
    row = effective_factory()
    with pytest.raises(IntegrityError), transaction.atomic():
        models.AttendanceMonthEffective.objects.create(
            month=f.month,
            person=f.pa,
            project=f.project,
            row=row.row,
            values={"role": "OTHER"},
            effective_at=row.effective_at,
            submitted_at=row.submitted_at,
        )
    with pytest.raises(IntegrityError), transaction.atomic():
        models.AttendanceMonthEffective.objects.create(
            month=f.month,
            person=f.other,
            project=f.project,
            department=f.pm.organization,
            row=row.row,
            effective_at=row.effective_at,
            submitted_at=row.submitted_at,
        )


def test_new_permissions_are_manual_only_and_in_full_catalog():
    from modules.iam.permission_catalog import CATALOG
    from modules.iam.use_cases.permission_conversion import MANUAL_ONLY_OPERATIONS

    for code in (
        "manage_attendance_scope",
        "view_attendance_month_summary",
        "reconcile_attendance_duplicates",
    ):
        assert "annotation." + code in CATALOG
        assert "annotation." + code in MANUAL_ONLY_OPERATIONS


def test_roster_department_uses_historical_assignment_not_current_org(domain_fixture):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from modules.annotation.attendance_month_queries import target_roster
    from modules.hr.models import EmploymentAssignment

    f = domain_fixture
    EmploymentAssignment.objects.filter(person=f.pa).update(
        effective_from=date(2026, 11, 1), organization=f.pm.organization
    )
    rows = target_roster(
        "DEPARTMENT",
        f.pm.organization,
        date(2026, 11, 1),
        datetime(2026, 11, 5, tzinfo=ZoneInfo("Asia/Shanghai")),
    )
    assert f.pa.pk in {r["person_id"] for r in rows}


def test_scope_configuration_validates_overlap_version_and_stable_ids(domain_fixture):
    from ninja.errors import HttpError

    from modules.annotation.use_cases.attendance_scope import save_attendance_scope
    from modules.hr.models import Person

    f = domain_fixture
    grant_operation(f.pm, "annotation.manage_attendance_scope")
    Person.objects.filter(pk__in=[f.pm.pk, f.pa.pk]).update(employment_status="EMPLOYED")
    data = dict(
        owner_pm_id=f.pm.pk,
        department_id=f.pm.organization_id,
        from_month="2026-11",
        pa_delegate_ids=[f.pa.pk],
        active=True,
    )
    result = save_attendance_scope(f.actor, data)
    assert result["pa_delegate_ids"] == [f.pa.pk]
    assert result["target_name"] == f.pm.organization.organization_name
    with pytest.raises(HttpError) as overlap:
        save_attendance_scope(f.actor, data)
    assert overlap.value.status_code == 409
    with pytest.raises(HttpError) as stale:
        save_attendance_scope(f.actor, {**data, "version": 5}, result["id"])
    assert stale.value.status_code == 409
    changed = save_attendance_scope(f.actor, {**data, "version": 1, "active": False}, result["id"])
    assert changed["version"] == 2 and changed["active"] is False
    with pytest.raises(HttpError):
        save_attendance_scope(f.actor, {**data, "project_id": f.project.pk})


def test_reconciliation_never_changes_totals_and_stales_on_effective_revision(
    domain_fixture, effective_factory
):
    from ninja.errors import HttpError

    from modules.annotation.attendance_month_queries import month_duplicates, month_summary
    from modules.annotation.use_cases.attendance_scope import reconcile_duplicate

    f = domain_fixture
    effective_factory(days="5")
    other = effective_factory(owner=f.other, days="10")
    grant_operation(f.pm, "annotation.view_monthly_attendance", "all")
    grant_operation(f.pm, "annotation.view_attendance_month_summary")
    grant_operation(f.pm, "annotation.reconcile_attendance_duplicates")
    duplicate = month_duplicates(f.actor, dict(month="2026-11"))["items"][0]
    payload = {key: duplicate[key] for key in ("month", "person_id", "project_id", "fingerprint")}
    payload.update(outcome="NORMAL_SEGMENT", note="Separate periods checked")
    assert reconcile_duplicate(f.actor, payload)["outcome"] == "NORMAL_SEGMENT"
    assert month_summary(f.actor, dict(month="2026-11"))["items"][0]["total_days"] == "15"
    other.version += 1
    other.save()
    refreshed = month_duplicates(f.actor, dict(month="2026-11"))["items"][0]
    assert refreshed["outcome"] == "" and refreshed["fingerprint"] != payload["fingerprint"]
    with pytest.raises(HttpError) as stale:
        reconcile_duplicate(f.actor, payload)
    assert stale.value.status_code == 409


def test_summary_queries_do_not_grow_with_people(domain_fixture, effective_factory):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    from modules.annotation.attendance_month_queries import month_summary
    from modules.hr.models import Person

    f = domain_fixture
    grant_operation(f.pm, "annotation.view_monthly_attendance", "all")
    grant_operation(f.pm, "annotation.view_attendance_month_summary")
    effective_factory()
    with CaptureQueriesContext(connection) as first:
        assert month_summary(f.actor, dict(month="2026-11"))["total"] == 1
    for index in range(10):
        person = Person.objects.create(employee_no=f"COUNTER-{index}", name=f"Person {index}")
        effective_factory(person=person)
    with CaptureQueriesContext(connection) as second:
        assert month_summary(f.actor, dict(month="2026-11"))["total"] == 11
    assert len(second) == len(first)


def test_read_revocation_and_person_scope_denial_take_effect_with_same_actor(
    domain_fixture, effective_factory
):
    from modules.annotation.attendance_month_queries import month_summary

    f = domain_fixture
    effective_factory()
    assert month_summary(f.actor, dict(month="2026-11", owner_pm_id=f.pm.pk))["total"] == 1
    grant_operation(f.pm, "annotation.view_monthly_attendance", "all", effect="deny")
    with pytest.raises(PermissionDenied):
        month_summary(f.actor, dict(month="2026-11", owner_pm_id=f.pm.pk))


def test_legacy_explicit_deny_is_not_bypassed_by_django_grant(domain_fixture):
    from django.contrib.auth.models import Permission

    from modules.annotation.attendance_month_access import MANAGE_SCOPE, require_operation
    from modules.iam.models import BusinessPermissionCutover

    f = domain_fixture
    BusinessPermissionCutover.objects.filter(pk=1).update(mode="LEGACY")
    permission = Permission.objects.get(
        content_type__app_label="annotation", codename="manage_attendance_scope"
    )
    f.actor.user_permissions.add(permission)
    assert require_operation(f.actor, MANAGE_SCOPE).pk == f.actor.pk
    grant_operation(f.pm, MANAGE_SCOPE, "all", effect="deny")
    with pytest.raises(PermissionDenied):
        require_operation(f.actor, MANAGE_SCOPE)


def test_read_http_contracts_paginate_and_include_versions(domain_fixture, effective_factory):
    from ninja.testing import TestClient

    from modules.annotation.attendance_scope_api import router

    f = domain_fixture
    first = effective_factory()
    effective_factory(project=f.second)
    client = TestClient(router)
    caps = client.get("/attendance/months/capabilities", auth=f.actor)
    assert caps.status_code == 200
    assert caps.json()["can_submit"] is True
    assert set(caps.json()) == {
        "can_read",
        "can_submit",
        "can_manage_scope",
        "can_view_summary",
        "can_reconcile_duplicates",
        "default_owner_pm_id",
        "selectable_months",
        "template_headers",
    }
    assert caps.json()["template_headers"] == list(integration.attendance_source_columns())
    owners = client.get("/attendance/months/owners?month=2026-11", auth=f.pa_actor)
    assert owners.status_code == 200
    assert f.pm.pk in {owner["id"] for owner in owners.json()["items"]}
    assert f.pa.pk not in {owner["id"] for owner in owners.json()["items"]}
    page = client.get(f"/attendance/months/{f.month.pk}/effective?limit=1", auth=f.actor)
    assert page.status_code == 200
    assert page.json()["total"] == 2
    assert page.json()["items"][0]["id"] == first.pk
    assert page.json()["items"][0]["version"] == 1
    assert page.json()["items"][0]["can_edit"] is True
    months = client.get("/attendance/months?month=2026-11", auth=f.actor)
    assert months.status_code == 200
    assert months.json()["items"][0]["latest_change_id"] is not None
    summary = client.get(
        f"/attendance/months/summary?month=2026-11&owner_pm_id={f.pm.pk}", auth=f.actor
    )
    assert summary.status_code == 200
    assert summary.json()["items"][0]["owners"][0]["owner_pm_id"] == f.pm.pk


def test_readonly_owners_and_global_summary_require_original_read_grant(
    domain_fixture, effective_factory
):
    from modules.annotation.attendance_month_queries import month_owners, month_summary
    from modules.iam.models import PermissionScope

    f = domain_fixture
    effective_factory()
    PermissionScope.objects.filter(
        person=f.pm, permission__codename="submit_monthly_attendance"
    ).delete()
    assert month_owners(f.actor, {"month": "2026-11"})["items"][0]["id"] == f.pm.pk
    grant_operation(f.pm, "annotation.view_attendance_month_summary")
    with pytest.raises(PermissionDenied):
        month_summary(f.actor, {"month": "2026-11"})


def test_department_roster_freezes_received_day_in_shanghai(domain_fixture):
    from datetime import datetime

    from modules.annotation.attendance_month_queries import target_roster
    from modules.hr.models import EmploymentAssignment

    f = domain_fixture
    EmploymentAssignment.objects.filter(person=f.pa).update(
        effective_from=date(2026, 11, 1), organization=f.pm.organization
    )
    rows = target_roster(
        "DEPARTMENT",
        f.pm.organization,
        date(2026, 11, 1),
        datetime(2026, 10, 31, 16, 30, tzinfo=UTC),
    )
    assert f.pa.pk in {row["person_id"] for row in rows}


def test_same_employee_can_attend_two_authorized_departments(domain_fixture):
    from datetime import datetime
    from uuid import uuid4
    from zoneinfo import ZoneInfo

    from modules.annotation.use_cases.attendance_month_validation import prepare_rows
    from modules.hr.models import EmploymentAssignment
    from modules.organization.models import Organization

    f = domain_fixture
    # The roster only admits assignments effective by the received day; pin the
    # helper's "today" assignment inside the month instead of relying on the run date.
    EmploymentAssignment.objects.filter(person=f.pa).update(effective_from=date(2026, 11, 1))
    departments = [f.pm.organization, f.other.organization]
    for index, department in enumerate(departments):
        Organization.objects.filter(pk=department.pk).update(organization_name=f"Delivery {index}")
        department.refresh_from_db()
        models.AttendanceResponsibility.objects.create(
            owner_pm=f.pm, department=department, from_month=f.month.month
        )
    change = models.AttendanceMonthChange.objects.create(
        month=f.month,
        actor=f.actor,
        submitted_at=datetime(2026, 11, 15, tzinfo=ZoneInfo("Asia/Shanghai")),
        idempotency_key=uuid4(),
    )
    raw = dict(
        employee_no=f.pa.employee_no,
        name=f.pa.name,
        project_code="",
        project_manager=f.pm.name,
        employee_type="线上",
        wage_days="5",
        attendance_days="5",
        remarks="Cross-department actual work",
    )
    candidates, missing, _ = prepare_rows(
        change,
        [
            (index + 1, {**raw, "project_name": department.organization_name})
            for index, department in enumerate(departments)
        ],
    )
    assert len(candidates) == 2 and not missing
    assert all(row.person_id == f.pa.pk and row.errors == [] for row in candidates)
    assert {row.department_id for row in candidates} == {d.pk for d in departments}


def test_department_registry_excludes_part_time_and_known_other_company(domain_fixture):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from modules.annotation.attendance_month_queries import target_roster
    from modules.hr.models import EmploymentAssignment, Person
    from modules.organization.models import Organization

    f = domain_fixture
    company = Organization.objects.create(
        organization_code="CROSS-C1", organization_name="Company 1", organization_type="COMPANY"
    )
    other_company = Organization.objects.create(
        organization_code="CROSS-C2", organization_name="Company 2", organization_type="COMPANY"
    )
    Organization.objects.filter(pk=f.pm.organization_id).update(company=company)
    target = Organization.objects.get(pk=f.pm.organization_id)
    EmploymentAssignment.objects.filter(person=f.pa).update(
        company=company, effective_from=date(2026, 11, 1)
    )
    EmploymentAssignment.objects.filter(person=f.other).update(
        company=other_company, effective_from=date(2026, 11, 1)
    )
    temporary = Person.objects.create(
        employee_no="TEMP-CROSS", name="Temporary", person_type="INTERNAL"
    )
    EmploymentAssignment.objects.create(
        person=temporary,
        organization=f.pa.organization,
        company=company,
        effective_from=date(2026, 11, 1),
        employment_type="PART_TIME",
    )
    rows = target_roster(
        "DEPARTMENT",
        target,
        f.month.month,
        datetime(2026, 11, 15, tzinfo=ZoneInfo("Asia/Shanghai")),
    )
    ids = {row["person_id"] for row in rows}
    assert f.pa.pk in ids
    assert f.other.pk not in ids and temporary.pk not in ids


def test_summary_permission_with_self_read_does_not_leak_other_month_metadata(
    domain_fixture, effective_factory
):
    from modules.annotation.attendance_month_queries import month_detail, month_list

    f = domain_fixture
    effective_factory()
    other = effective_factory(owner=f.other, days="12")
    grant_operation(f.pm, "annotation.view_attendance_month_summary")
    result = month_list(f.actor, {"month": "2026-11"})
    assert {row["owner_pm_id"] for row in result["items"]} == {f.pm.pk}
    assert result["total"] == 1
    with pytest.raises(PermissionDenied):
        month_detail(f.actor, other.month_id)


def test_partial_pa_summary_grant_does_not_reveal_latest_hidden_target_change(
    domain_fixture, effective_factory
):
    from modules.annotation.attendance_month_queries import month_detail, month_list

    f = domain_fixture
    effective_factory()
    effective_factory(project=f.second)
    grant_operation(f.pa, "annotation.view_attendance_month_summary")
    result = month_detail(f.pa_actor, f.month.pk)
    assert result["effective_count"] == 1
    assert result["latest_change_id"] is None and result["latest_status"] == ""
    page = month_list(f.pa_actor, {"month": "2026-11"})
    assert page["items"][0]["latest_change_id"] is None


def test_submit_only_month_metadata_is_available_without_effective_values(
    domain_fixture, effective_factory, monkeypatch
):
    from modules.annotation import services
    from modules.annotation.attendance_month_queries import (
        month_detail,
        month_effective,
        month_list,
    )
    from modules.iam.models import PermissionScope

    f = domain_fixture
    effective_factory()
    PermissionScope.objects.filter(
        person=f.pm, permission__codename="view_monthly_attendance"
    ).delete()
    grant_operation(f.pm, "annotation.view_monthly_attendance", "all", effect="deny")
    page = month_list(f.actor, {"month": "2026-11"})
    assert page["total"] == 1
    item = page["items"][0]
    assert item["totals"] is None and item["effective_count"] is None
    assert item["latest_change_id"] is None and item["latest_status"] == ""
    assert month_detail(f.actor, f.month.pk) == item
    from datetime import datetime

    from modules.annotation.attendance_clock import SHANGHAI
    from modules.annotation.use_cases import attendance_month_changes

    monkeypatch.setattr(
        attendance_month_changes, "attendance_now", lambda: datetime(2026, 11, 3, tzinfo=SHANGHAI)
    )
    assert (
        services.ensure_attendance_month(f.actor, {"owner_pm_id": f.pm.pk, "month": "2026-11"})[
            "id"
        ]
        == f.month.pk
    )
    with pytest.raises(PermissionDenied):
        month_effective(f.actor, f.month.pk, {})


@pytest.mark.parametrize("employment_status", [None, "LEAVING"])
def test_scope_configuration_accepts_unknown_or_leaving_staff(domain_fixture, employment_status):
    from modules.annotation.use_cases.attendance_scope import save_attendance_scope, scope_options
    from modules.hr.models import Person

    f = domain_fixture
    grant_operation(f.other, "annotation.manage_attendance_scope")
    Person.objects.filter(pk__in=[f.pm.pk, f.pa.pk]).update(employment_status=employment_status)
    options = scope_options(f.other_actor, {"kind": "PERSON"})
    assert {f.pm.pk, f.pa.pk} <= {row["id"] for row in options["items"]}
    result = save_attendance_scope(
        f.other_actor,
        dict(
            owner_pm_id=f.pm.pk,
            department_id=f.pm.organization_id,
            from_month="2026-11",
            pa_delegate_ids=[f.pa.pk],
        ),
    )
    assert result["owner_pm_id"] == f.pm.pk and result["pa_delegate_ids"] == [f.pa.pk]


def test_scope_configuration_excludes_known_departed_staff(domain_fixture):
    from ninja.errors import HttpError

    from modules.annotation.use_cases.attendance_scope import save_attendance_scope, scope_options
    from modules.hr.models import Person

    f = domain_fixture
    grant_operation(f.pm, "annotation.manage_attendance_scope")
    Person.objects.filter(pk=f.pa.pk).update(employment_status="LEFT")
    assert f.pa.pk not in {row["id"] for row in scope_options(f.actor, {"kind": "PERSON"})["items"]}
    with pytest.raises(HttpError) as invalid:
        save_attendance_scope(
            f.actor,
            dict(
                owner_pm_id=f.pm.pk,
                department_id=f.pm.organization_id,
                from_month="2026-11",
                pa_delegate_ids=[f.pa.pk],
            ),
        )
    assert invalid.value.status_code == 422
    assert models.AttendanceResponsibility.objects.count() == 0


@pytest.mark.parametrize("status", ["PREVIEW", "PENDING_REVIEW"])
def test_pa_first_submission_month_is_visible_and_target_safe_to_resume(domain_fixture, status):
    from uuid import uuid4

    from django.utils import timezone

    from modules.annotation import services
    from modules.annotation.attendance_month_queries import month_list

    f = domain_fixture
    change = models.AttendanceMonthChange.objects.create(
        month=f.month,
        actor=f.pa_actor,
        submitted_at=timezone.now(),
        idempotency_key=uuid4(),
        status=status,
        valid_count=1,
    )
    models.AttendanceMonthRow.objects.create(
        change=change,
        ordinal=1,
        project=f.project,
        person=f.pa,
        employee_no=f.pa.employee_no,
        name=f.pa.name,
        values={"attendance_days": "5"},
    )
    hidden = models.AttendanceMonthChange.objects.create(
        month=f.month,
        actor=f.actor,
        submitted_at=timezone.now(),
        idempotency_key=uuid4(),
        status="REJECTED",
    )
    models.AttendanceMonthRow.objects.create(
        change=hidden,
        ordinal=1,
        project=f.second,
        person=f.other,
        employee_no=f.other.employee_no,
        name="hidden",
        values={"attendance_days": "12"},
    )
    page = month_list(f.pa_actor, {"month": "2026-11"})
    assert page["total"] == 1
    item = page["items"][0]
    assert item["id"] == f.month.pk
    assert item["latest_change_id"] is None and item["latest_status"] == ""
    assert item["totals"]["total_days"] is None
    history = services.attendance_month_changes(f.pa_actor, f.month.pk, {})
    assert [row["id"] for row in history["items"]] == [change.pk]
    assert services.attendance_month_change_detail(f.pa_actor, change.pk)["id"] == change.pk


def test_except_self_read_does_not_expose_own_latest_state_through_submit_metadata(
    domain_fixture, effective_factory
):
    from modules.annotation.attendance_month_queries import month_list
    from modules.iam.models import PermissionScope

    f = domain_fixture
    effective_factory()
    PermissionScope.objects.filter(
        person=f.pm, permission__codename="view_monthly_attendance"
    ).update(scope="all")
    grant_operation(f.pm, "annotation.view_monthly_attendance", "self", effect="deny")
    page = month_list(f.actor, {"month": "2026-11"})
    assert page["total"] == 1
    item = page["items"][0]
    assert item["latest_change_id"] is None and item["latest_status"] == ""
    assert item["totals"] is None and item["effective_count"] is None


def test_exact_target_filter_and_read_visible_options(domain_fixture, effective_factory):
    from ninja.testing import TestClient

    from modules.annotation.attendance_scope_api import router
    from modules.iam.models import PermissionScope

    f = domain_fixture
    first = effective_factory()
    second = effective_factory(project=f.second)
    PermissionScope.objects.filter(
        person=f.pm, permission__codename="submit_monthly_attendance"
    ).delete()
    client = TestClient(router)
    url = f"/attendance/months/{f.month.pk}/effective"
    result = client.get(f"{url}?target_type=PROJECT&target_id={f.second.pk}&limit=1", auth=f.actor)
    assert result.status_code == 200
    assert result.json()["total"] == 1
    assert [row["id"] for row in result.json()["items"]] == [second.pk]
    assert (
        client.get(f"{url}?target_type=PROJECT&target_id={f.second.pk}", auth=f.pa_actor).json()[
            "total"
        ]
        == 0
    )
    assert client.get(f"{url}?target_id={f.second.pk}", auth=f.actor).status_code == 422
    assert client.get(f"{url}?target_type=PROJECT&target_id=0", auth=f.actor).status_code == 422
    choices = client.get(f"{url}-targets", auth=f.actor)
    assert choices.status_code == 200
    assert {row["target_id"] for row in choices.json()["items"]} == {f.project.pk, f.second.pk}
    pa_choices = client.get(f"{url}-targets", auth=f.pa_actor).json()
    assert [row["target_id"] for row in pa_choices["items"]] == [f.project.pk]
    first.is_removed = True
    first.save(update_fields=["is_removed"])
    assert client.get(f"{url}-targets", auth=f.pa_actor).json()["items"] == []
