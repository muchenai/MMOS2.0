"""地点准备只校验不写人员；真实审批接入前禁止任何地点自动生效。"""

from datetime import date
from uuid import uuid4

import pytest
from django.core.exceptions import PermissionDenied
from django.db.models.deletion import ProtectedError
from django.http import Http404
from django.utils import timezone
from ninja.errors import HttpError
from tests.granular_helpers import grant_operation

from modules.audit.models import BusinessOperation
from modules.hr import services
from modules.hr.models import EmploymentAssignment, PendingOnboarding, Person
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


def test_directory_reads_confirmed_location_without_promoting_legacy_text(prepared):
    user, person, location = prepared
    person.work_location = location.name
    person.save(update_fields=["work_location"])
    assert services.person_detail(user, person.pk)["current_work_location"] is None

    person.work_location_ref = location
    person.save(update_fields=["work_location_ref"])
    expected = {"id": location.pk, "code": location.code, "name": location.name}
    assert services.person_detail(user, person.pk)["current_work_location"] == expected
    page = services.people_page(user, search=person.employee_no)
    assert page["items"][0]["current_work_location"] == expected


def test_onboarding_location_is_versioned_and_kept_on_the_onboarding_record(prepared):
    user, person, location = prepared
    onboarding = PendingOnboarding.objects.create(person=person)
    data = {"expected_version": 0, "work_location_id": location.pk}
    saved = services.save_onboarding_work_location(user, onboarding.pk, data)
    assert saved == {
        "onboarding_id": onboarding.pk,
        "work_location_id": location.pk,
        "version": 1,
        "applied_at": None,
    }
    assert services.onboarding_work_location(user, onboarding.pk) == saved
    with pytest.raises(HttpError) as exc:
        services.save_onboarding_work_location(user, onboarding.pk, data)
    assert exc.value.status_code == 409
    assert (
        services.save_onboarding_work_location(user, onboarding.pk, data | {"expected_version": 1})
        == saved
    )
    assert BusinessOperation.objects.filter(action="onboarding.work_location_saved").count() == 1
    person.refresh_from_db()
    assert person.work_location_ref_id is None


def test_unlinked_or_ineligible_onboarding_location_is_rejected(prepared):
    user, person, location = prepared
    unlinked = PendingOnboarding.objects.create()
    data = {"expected_version": 0, "work_location_id": location.pk}
    with pytest.raises(Http404):
        services.save_onboarding_work_location(user, unlinked.pk, data)
    linked = PendingOnboarding.objects.create(person=person)
    location.status = "PREPARING"
    location.save(update_fields=["status"])
    with pytest.raises(HttpError) as exc:
        services.save_onboarding_work_location(user, linked.pk, data)
    assert exc.value.status_code == 422
    linked.refresh_from_db()
    assert linked.work_location_id is None and linked.work_location_version == 0


def test_onboarding_location_registration_updates_directory_once(prepared):
    user, person, location = prepared
    manager = Person.objects.create(name="测试直属经理", company_id=person.company_id)
    person.manager = manager
    person.hire_date = timezone.localdate()
    person.save(update_fields=["manager", "hire_date"])
    EmploymentAssignment.objects.filter(person=person).update(
        manager=manager, effective_from=person.hire_date
    )
    onboarding = PendingOnboarding.objects.create(person=person, work_location=location)

    result = services.apply_onboarding_work_location(user, onboarding.pk, {"expected_version": 0})
    assert result["version"] == 1 and result["applied_at"] is not None
    assert (
        services.apply_onboarding_work_location(user, onboarding.pk, {"expected_version": 0})
        == result
    )
    assert services.person_detail(user, person.pk)["current_work_location"]["id"] == location.pk
    person.refresh_from_db()
    assert person.work_location_ref_id == location.pk
    assignment = EmploymentAssignment.objects.get(person=person)
    assert assignment.work_location_id == location.pk
    assert assignment.work_location_name_snapshot == location.name
    assert BusinessOperation.objects.filter(action="onboarding.work_location_applied").count() == 1
    with pytest.raises(HttpError) as exc:
        services.save_onboarding_work_location(
            user, onboarding.pk, {"work_location_id": location.pk, "expected_version": 1}
        )
    assert exc.value.status_code == 409


def test_onboarding_location_fills_hire_segment_and_later_manager_only_segments(prepared):
    """换项、调休恢复在入职后开了只换直属经理的新段：入职地点一并补到这些段。"""
    from datetime import timedelta

    from modules.hr.use_cases.assignment_write import replace_assignment

    user, person, location = prepared
    first = Person.objects.create(name="入职经理", company_id=person.company_id)
    second = Person.objects.create(name="换项经理", company_id=person.company_id)
    person.manager = first
    person.hire_date = timezone.localdate() - timedelta(days=10)
    person.save(update_fields=["manager", "hire_date"])
    EmploymentAssignment.objects.filter(person=person).update(
        manager=first, effective_from=person.hire_date
    )
    hire = EmploymentAssignment.objects.get(person=person)
    later = replace_assignment(
        actor=None,
        person=person,
        current=hire,
        company=hire.company,
        department=hire.organization,
        position=hire.position,
        manager=second,
        date=timezone.localdate() - timedelta(days=3),
        reason="正式换项生效",
    )
    onboarding = PendingOnboarding.objects.create(person=person, work_location=location)

    services.apply_onboarding_work_location(user, onboarding.pk, {"expected_version": 0})

    for segment in (hire, later):
        segment.refresh_from_db()
        assert (segment.work_location_id, segment.work_location_name_snapshot) == (
            location.pk,
            location.name,
        )
    person.refresh_from_db()
    assert person.work_location_ref_id == location.pk


def _hire_with_assignment(person, hire_date):
    manager = Person.objects.create(name="入职经理", company_id=person.company_id)
    person.manager = manager
    person.hire_date = hire_date
    person.save(update_fields=["manager", "hire_date"])
    EmploymentAssignment.objects.filter(person=person).update(
        manager=manager, effective_from=hire_date
    )
    return EmploymentAssignment.objects.get(person=person)


def test_onboarding_location_still_fills_after_same_day_correction(prepared):
    """入职当天 HR 更正任职（当天被替换的记录不在链上），与原先一样可以补录。"""
    from modules.hr.use_cases.assignment_write import replace_assignment

    user, person, location = prepared
    hire = _hire_with_assignment(person, timezone.localdate())
    person.job_level = "P6"
    person.save(update_fields=["job_level"])
    corrected = replace_assignment(
        actor=None,
        person=person,
        current=hire,
        company=hire.company,
        department=hire.organization,
        position=hire.position,
        manager=hire.manager,
        date=hire.effective_from,
        reason="入职当天更正职级",
    )
    onboarding = PendingOnboarding.objects.create(person=person, work_location=location)

    services.apply_onboarding_work_location(user, onboarding.pk, {"expected_version": 0})

    corrected.refresh_from_db()
    hire.refresh_from_db()
    assert corrected.work_location_id == location.pk
    assert hire.work_location_id is None


def test_onboarding_location_rejects_chain_with_changed_facts(prepared):
    from datetime import timedelta

    from modules.hr.use_cases.assignment_write import replace_assignment

    user, person, location = prepared
    hire = _hire_with_assignment(person, timezone.localdate() - timedelta(days=10))
    person.job_level = "P6"
    person.save(update_fields=["job_level"])
    later = replace_assignment(
        actor=None,
        person=person,
        current=hire,
        company=hire.company,
        department=hire.organization,
        position=hire.position,
        manager=hire.manager,
        date=timezone.localdate() - timedelta(days=3),
        reason="职级调整",
    )
    onboarding = PendingOnboarding.objects.create(person=person, work_location=location)

    with pytest.raises(HttpError) as exc:
        services.apply_onboarding_work_location(user, onboarding.pk, {"expected_version": 0})

    assert exc.value.status_code == 409
    assert "当前任职不是地点为空的入职任职" in str(exc.value.message)
    hire.refresh_from_db()
    later.refresh_from_db()
    assert hire.work_location_id is None
    assert later.work_location_id is None


def test_onboarding_location_registration_requires_complete_assignment(prepared):
    user, person, location = prepared
    onboarding = PendingOnboarding.objects.create(person=person, work_location=location)
    with pytest.raises(HttpError) as exc:
        services.apply_onboarding_work_location(user, onboarding.pk, {"expected_version": 0})
    assert exc.value.status_code == 409
    assert services.person_detail(user, person.pk)["current_work_location"] is None
