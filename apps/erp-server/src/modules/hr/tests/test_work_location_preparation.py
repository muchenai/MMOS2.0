"""地点准备只校验不写人员；真实审批接入前禁止任何地点自动生效。"""

from datetime import date
from uuid import uuid4

import pytest
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.db.models.deletion import ProtectedError
from django.http import Http404
from ninja.errors import HttpError
from tests.granular_helpers import grant_operation

from modules.audit.models import BusinessOperation
from modules.hr import services
from modules.hr.models import EmploymentAssignment, Person
from modules.iam.models import PermissionScope
from modules.iam.tests.test_company_global_qualification import actor as actor
from modules.organization import services as organization
from modules.organization.models import WorkLocation

pytestmark = pytest.mark.django_db


@pytest.fixture
def prepared(actor):
    user, person = actor
    for code in ["hr.view_people", "hr.edit_person", "organization.view_work_locations"]:
        grant_operation(person, code)
    location = WorkLocation.objects.create(
        code="LOC-PREP",
        name="线上",
        status="IN_USE",
        validity_mode="ALWAYS_ENABLED",
        creation_key=uuid4(),
        created_by=user,
    )
    return user, person, location


def payload(person, location, **changes):
    return (
        dict(
            work_location_id=location.pk,
            business_day=date(2026, 11, 10),
            expected_assignment_version=person.assignment_version,
        )
        | changes
    )


def snapshot():
    return (
        list(Person.objects.order_by("pk").values()),
        list(EmploymentAssignment.objects.order_by("pk").values()),
        BusinessOperation.objects.count(),
    )


def test_preparation_does_not_write_or_auto_match_legacy_text(prepared):
    user, person, location = prepared
    person.work_location = location.name
    person.save(update_fields=["work_location"])
    before = snapshot()
    result = services.prepare_person_work_location(user, person.pk, payload(person, location))
    assert result["ready_to_apply"] is False
    assert result["current_location_id"] is None
    assert result["proposed_location"]["id"] == location.pk
    assert snapshot() == before


@pytest.mark.parametrize("state", ["ABANDONED", "PREPARING"])
def test_inactive_location_rejected(prepared, state):
    user, person, location = prepared
    location.status = state
    location.save(update_fields=["status"])
    with pytest.raises(HttpError) as exc:
        services.prepare_person_work_location(user, person.pk, payload(person, location))
    assert exc.value.status_code == 422


@pytest.mark.parametrize(
    "day,allowed",
    [("2026-11-09", False), ("2026-11-10", True), ("2026-11-20", True), ("2026-11-21", False)],
)
def test_preparation_uses_explicit_business_date(prepared, day, allowed):
    user, person, location = prepared
    location.validity_mode = "DATE_RANGE"
    location.valid_from, location.valid_until = date(2026, 11, 10), date(2026, 11, 20)
    location.save()
    data = payload(person, location, business_day=day)
    if allowed:
        assert not services.prepare_person_work_location(user, person.pk, data)["ready_to_apply"]
    else:
        with pytest.raises(HttpError):
            services.prepare_person_work_location(user, person.pk, data)


def test_version_conflict_and_approval_placeholder_never_write(prepared):
    user, person, location = prepared
    before = snapshot()
    with pytest.raises(HttpError) as exc:
        services.prepare_person_work_location(
            user, person.pk, payload(person, location, expected_assignment_version=999)
        )
    assert exc.value.status_code == 409
    with pytest.raises(HttpError) as exc:
        services.apply_approved_work_location_change(1)
    assert exc.value.status_code == 409
    assert snapshot() == before


@pytest.mark.parametrize("code", ["view_people", "edit_person", "view_work_locations"])
def test_permission_revocation_is_rechecked(prepared, code):
    user, person, location = prepared
    PermissionScope.objects.filter(permission__codename=code).update(is_active=False)
    with pytest.raises(PermissionDenied):
        services.prepare_person_work_location(user, person.pk, payload(person, location))


def test_edit_scope_does_not_allow_other_person(prepared):
    user, person, location = prepared
    PermissionScope.objects.filter(permission__codename="edit_person").update(scope="self")
    other = Person.objects.create(employee_no="OUTSIDE", name="其他人员", company=person.company)
    with pytest.raises(Http404):
        services.prepare_person_work_location(user, other.pk, payload(other, location))


def test_inactive_account_is_rejected(prepared):
    user, person, location = prepared
    user.is_active = False
    user.save(update_fields=["is_active"])
    with pytest.raises(PermissionDenied):
        services.prepare_person_work_location(user, person.pk, payload(person, location))


def test_person_reference_protects_location_and_retains_old_text(prepared):
    user, person, location = prepared
    # 仅测试模型关联；产品没有新增可直接执行此写入的接口。
    person.work_location_ref, person.work_location = location, "历史地点原文"
    person.save(update_fields=["work_location_ref", "work_location"])
    with pytest.raises(ProtectedError):
        location.delete()
    grant_operation(person, "organization.delete_work_location")
    with pytest.raises(HttpError):
        organization.delete_work_location(
            user, {"expected_version": location.version}, location_id=location.pk
        )
    person.refresh_from_db()
    assert person.work_location == "历史地点原文" and person.work_location_ref_id == location.pk


@pytest.mark.django_db(transaction=True)
def test_migration_retains_legacy_text_without_automatic_link():
    executor = MigrationExecutor(connection)
    latest = executor.loader.graph.leaf_nodes()
    try:
        executor.migrate([("hr", "0020_probation_status")])
        apps = executor.loader.project_state([("hr", "0020_probation_status")]).apps
        old_person = apps.get_model("hr", "Person").objects.create(
            employee_no="LOCATION-MIGRATION", name="迁移测试", work_location="保留旧地点"
        )
        executor = MigrationExecutor(connection)
        executor.migrate(latest)
        row = Person.objects.get(pk=old_person.pk)
        assert row.work_location == "保留旧地点" and row.work_location_ref_id is None
    finally:
        MigrationExecutor(connection).migrate(latest)
