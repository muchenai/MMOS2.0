from datetime import date
from uuid import uuid4

import pytest
from django.core.exceptions import PermissionDenied
from ninja.errors import HttpError
from tests.granular_helpers import (
    activate_granular_permissions,
    create_ready_actor,
    grant_operation,
)

from modules.audit.models import BusinessOperation
from modules.organization import services
from modules.organization.models import WorkLocation

pytestmark = pytest.mark.django_db


@pytest.fixture
def owner(settings):
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="work-locations")
    for operation in (
        "view_work_locations",
        "create_work_location",
        "edit_work_location",
        "delete_work_location",
    ):
        grant_operation(person, "organization." + operation)
    return actor


def command(**overrides):
    return (
        dict(
            name="线上",
            address="无",
            status="IN_USE",
            validity_mode="ALWAYS_ENABLED",
            idempotency_key=uuid4(),
        )
        | overrides
    )


def test_create_retry_is_one_record_and_one_audit(owner):
    payload = command()
    first = services.save_work_location(owner, payload)
    assert services.save_work_location(owner, payload) == first
    assert WorkLocation.objects.count() == 1
    assert BusinessOperation.objects.filter(action="work_location.created").count() == 1
    assert first["selectable"] is True


def test_duplicate_trimmed_name_is_conflict(owner):
    services.save_work_location(owner, command())
    with pytest.raises(HttpError) as exc:
        services.save_work_location(owner, command(name=" 线上 "))
    assert exc.value.status_code == 409
    assert WorkLocation.objects.count() == 1


def test_update_checks_version_and_keeps_identity(owner):
    first = services.save_work_location(owner, command())
    values = command(name="驻场", status="ABANDONED")
    values.pop("idempotency_key")
    values["expected_version"] = first["version"]
    second = services.save_work_location(owner, values, location_id=first["id"])
    assert second["code"] == first["code"]
    assert second["version"] == first["version"] + 1
    assert second["selectable"] is False
    with pytest.raises(HttpError) as exc:
        services.save_work_location(owner, values, location_id=first["id"])
    assert exc.value.status_code == 409


def test_missing_actor_is_denied(owner):
    with pytest.raises(PermissionDenied):
        services.list_work_locations(None)
    with pytest.raises(PermissionDenied):
        services.save_work_location(None, command())


def test_invalid_dates_do_not_write(owner):
    for start, end in [(None, date(2026, 11, 9)), (date(2026, 11, 10), date(2026, 11, 9))]:
        with pytest.raises(HttpError) as exc:
            services.save_work_location(
                owner, command(validity_mode="DATE_RANGE", valid_from=start, valid_until=end)
            )
        assert exc.value.status_code == 422
    assert not WorkLocation.objects.exists()


def test_changed_request_key_cannot_overwrite(owner):
    payload = command()
    services.save_work_location(owner, payload)
    with pytest.raises(HttpError) as exc:
        services.save_work_location(owner, payload | {"name": "驻场"})
    assert exc.value.status_code == 409
    assert WorkLocation.objects.get().name == "线上"


def test_read_permission_does_not_grant_create(owner, settings):
    actor, person = create_ready_actor(settings, suffix="location-reader")
    grant_operation(person, "organization.view_work_locations")
    assert services.list_work_locations(actor)["items"] == []
    with pytest.raises(PermissionDenied):
        services.save_work_location(actor, command())


def test_audit_failure_rolls_back(owner, monkeypatch):
    from modules.organization.use_cases import work_locations

    def fail(**kwargs):
        raise RuntimeError("audit failed")

    monkeypatch.setattr(work_locations, "record_business_operation", fail)
    with pytest.raises(RuntimeError):
        services.save_work_location(owner, command())
    assert not WorkLocation.objects.exists()


def test_create_permission_does_not_grant_edit(settings):
    # 查看、新增、编辑独立授权：允许新增也不能借此修改已有地点。
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="location-creator")
    grant_operation(person, "organization.view_work_locations")
    grant_operation(person, "organization.create_work_location")
    created = services.save_work_location(actor, command())
    payload = command(name="不得改名")
    payload.pop("idempotency_key")
    with pytest.raises(PermissionDenied):
        services.save_work_location(
            actor, payload | {"expected_version": created["version"]}, location_id=created["id"]
        )
    assert WorkLocation.objects.get(pk=created["id"]).name == "线上"


def test_delete_retry_hides_row_and_blocks_original_create_retry(owner):
    payload = command()
    row = services.save_work_location(owner, payload)
    deletion = {"expected_version": row["version"]}
    assert services.delete_work_location(owner, deletion, location_id=row["id"]) == {
        "deleted": True
    }
    assert services.delete_work_location(owner, deletion, location_id=row["id"]) == {
        "deleted": True
    }
    assert services.list_work_locations(owner)["items"] == []
    assert WorkLocation.objects.get(pk=row["id"]).deleted_at is not None
    assert BusinessOperation.objects.filter(action="work_location.deleted").count() == 1
    with pytest.raises(HttpError) as exc:
        services.save_work_location(owner, payload)
    assert exc.value.status_code == 409
    # 删除后可用新请求重新维护同名地点，但不复用旧身份。
    other = services.save_work_location(owner, command())
    assert other["id"] != row["id"] and other["code"] != row["code"]


def test_delete_requires_independent_permission(owner):
    from modules.iam.models import PermissionScope, UserPersonLink

    person = UserPersonLink.objects.get(user=owner).person
    row = services.save_work_location(owner, command())
    PermissionScope.objects.filter(
        person=person, permission__codename="delete_work_location"
    ).delete()
    with pytest.raises(PermissionDenied):
        services.delete_work_location(owner, {"expected_version": 1}, location_id=row["id"])
    assert WorkLocation.objects.get().deleted_at is None


def test_delete_stale_version_or_unverified_source_keeps_row(owner):
    row = services.save_work_location(owner, command())
    with pytest.raises(HttpError) as exc:
        services.delete_work_location(owner, {"expected_version": 2}, location_id=row["id"])
    assert exc.value.status_code == 409
    WorkLocation.objects.filter(pk=row["id"]).update(source_code="source-not-yet-verified")
    with pytest.raises(HttpError) as exc:
        services.delete_work_location(owner, {"expected_version": 1}, location_id=row["id"])
    assert exc.value.status_code == 409
    assert WorkLocation.objects.get().deleted_at is None


def test_delete_audit_failure_rolls_back(owner, monkeypatch):
    row = services.save_work_location(owner, command())

    def fail(**kwargs):
        raise RuntimeError("test audit failure")

    monkeypatch.setattr(
        "modules.organization.use_cases.work_locations.record_business_operation", fail
    )
    with pytest.raises(RuntimeError):
        services.delete_work_location(owner, {"expected_version": 1}, location_id=row["id"])
    assert WorkLocation.objects.get().deleted_at is None


@pytest.mark.parametrize("renamed", [False, True])
def test_legacy_person_location_blocks_deletion_even_after_rename(owner, renamed):
    from modules.hr.models import Person

    row = services.save_work_location(owner, command())
    Person.objects.filter(employee_no="P-work-locations").update(work_location=" 线上 ")
    if renamed:
        values = command(name="地点新名称")
        values.pop("idempotency_key")
        row = services.save_work_location(
            owner, values | {"expected_version": 1}, location_id=row["id"]
        )
    with pytest.raises(HttpError) as exc:
        services.delete_work_location(
            owner, {"expected_version": row["version"]}, location_id=row["id"]
        )
    assert exc.value.status_code == 409
    assert WorkLocation.objects.get().deleted_at is None
    assert Person.objects.get(employee_no="P-work-locations").work_location == " 线上 "
