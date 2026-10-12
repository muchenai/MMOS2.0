import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from ninja.errors import HttpError

from modules.hr.models import EmploymentAssignment, Person
from modules.integration.models import IntegrationSyncBatch
from modules.integration.services import (
    build_directory_preview,
    confirm_directory_batch,
    directory_batch,
    request_directory_sync,
    resolve_directory_item,
)
from modules.organization.models import FeishuDepartmentMapping, Organization, Position


@pytest.fixture
def hr_actor(db, settings):
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant-a"]
    settings.FEISHU_CLIENT_ID = "cli-test"
    return get_user_model().objects.create_superuser(username="hr-admin", password="unused")


def snapshot():
    return {
        "scope": {"department_ids": ["D1"], "user_ids": [], "complete": True},
        "departments": [
            {"external_id": "od-1", "name": "研发部", "parent_external_id": "0"},
        ],
        "users": [
            {
                "open_id": "ou-1",
                "employee_no": "E-1",
                "name": "张三",
                "status": "ACTIVE",
                "department_ids": ["od-1"],
                "job_title": "工程师",
            },
            {
                "open_id": "ou-2",
                "employee_no": "",
                "name": "无工号",
                "status": "ACTIVE",
                "department_ids": ["od-1"],
                "job_title": "工程师",
            },
        ],
    }


@pytest.mark.django_db
def test_first_batch_requires_review_and_confirmation_without_login_grant(hr_actor, monkeypatch):
    from modules.integration.use_cases import directory_review

    monkeypatch.setattr(
        directory_review.FeishuContactClient, "organization_snapshot", lambda self: snapshot()
    )
    batch = request_directory_sync(hr_actor, enqueue=False)
    build_directory_preview(batch.pk)
    batch.refresh_from_db()
    assert batch.mode == "INITIAL"
    assert batch.status == "PREVIEW"
    assert batch.details["summary"]["missing"] == 1
    with pytest.raises(HttpError):
        confirm_directory_batch(hr_actor, batch.pk)
    resolve_directory_item(hr_actor, batch.pk, "ou-2", action="SKIP")
    with pytest.raises(HttpError) as caught:
        confirm_directory_batch(hr_actor, batch.pk)
    assert caught.value.status_code == 503
    assert not Person.objects.exists() and not EmploymentAssignment.objects.exists()
    assert not Organization.objects.exists()
    batch.refresh_from_db()
    assert batch.status == "PREVIEW"


@pytest.mark.django_db
def test_later_batch_is_diff_only_and_preserves_manual_person_data(hr_actor, monkeypatch):
    from modules.integration.use_cases import directory_review

    monkeypatch.setattr(
        directory_review.FeishuContactClient, "organization_snapshot", lambda self: snapshot()
    )
    first = request_directory_sync(hr_actor, enqueue=False)
    build_directory_preview(first.pk)
    resolve_directory_item(hr_actor, first.pk, "ou-2", action="SKIP")
    # 明确的历史已确认记录，不经退役 JSON 写链构造 fixture。
    first.status = "CONFIRMED"
    first.save(update_fields=["status"])
    department = Organization.objects.create(organization_code="D", organization_name="研发部")
    FeishuDepartmentMapping.objects.create(
        tenant_key="tenant-a", external_id="od-1", organization=department
    )
    position = Position.objects.create(
        position_code="P", position_name="工程师", organization=department
    )
    person = Person.objects.create(
        employee_no="E-1", name="人工维护姓名", organization=department, position=position
    )
    from django.utils import timezone

    EmploymentAssignment.objects.create(
        person=person,
        organization=department,
        position=position,
        effective_from=timezone.localdate(),
    )
    changed = snapshot()
    changed["departments"][0]["name"] = "产品研发部"
    monkeypatch.setattr(
        directory_review.FeishuContactClient, "organization_snapshot", lambda self: changed
    )
    second = request_directory_sync(hr_actor, enqueue=False)
    build_directory_preview(second.pk)
    info = directory_batch(hr_actor, second.pk)
    assert info["mode"] == "DIFF"
    assert info["items"][0]["classification"] == "DIFF"
    assert info["departments"][0]["classification"] == "DIFF"
    with pytest.raises(HttpError):
        confirm_directory_batch(hr_actor, second.pk)
    person.refresh_from_db()
    assert person.name == "人工维护姓名"


@pytest.mark.django_db
def test_sync_denies_unprivileged_actor_and_does_not_write(hr_actor):
    actor = get_user_model().objects.create_user(username="ordinary", password="unused")
    with pytest.raises(PermissionDenied):
        request_directory_sync(actor, enqueue=False)
    assert not IntegrationSyncBatch.objects.exists()
    assert not Organization.objects.exists()


@pytest.mark.django_db
def test_batch_detail_is_limited_to_configured_tenant(hr_actor):
    hidden = IntegrationSyncBatch.objects.create(tenant_key="tenant-b", status="PREVIEW")
    from django.http import Http404

    with pytest.raises(Http404):
        directory_batch(hr_actor, hidden.pk)


@pytest.mark.django_db
def test_failed_upstream_keeps_batch_for_observation(hr_actor, monkeypatch):
    from modules.integration.feishu.oauth_client import FeishuError
    from modules.integration.use_cases import directory_review

    def fail(self):
        raise FeishuError("feishu_unavailable")

    monkeypatch.setattr(directory_review.FeishuContactClient, "organization_snapshot", fail)
    batch = request_directory_sync(hr_actor, enqueue=False)
    with pytest.raises(FeishuError):
        build_directory_preview(batch.pk)
    batch.refresh_from_db()
    assert batch.status == "FAILED"
    assert batch.error_code == "feishu_unavailable"


@pytest.mark.django_db
def test_unexpected_snapshot_failure_does_not_leave_batch_running(hr_actor, monkeypatch):
    from modules.integration.use_cases import directory_review

    def fail(self):
        raise RuntimeError("unexpected client failure")

    monkeypatch.setattr(directory_review.FeishuContactClient, "organization_snapshot", fail)
    batch = request_directory_sync(hr_actor, enqueue=False)
    with pytest.raises(RuntimeError):
        build_directory_preview(batch.pk)
    batch.refresh_from_db()
    assert batch.status == "FAILED"
    assert batch.error_code == "snapshot_failed"


@pytest.mark.django_db(transaction=True)
def test_queue_failure_is_visible_on_batch(hr_actor, monkeypatch):
    from modules.integration.tasks import build_directory_preview_task

    def fail(_):
        raise RuntimeError("broker is unavailable")

    monkeypatch.setattr(build_directory_preview_task, "delay", fail)
    batch = request_directory_sync(hr_actor)
    batch.refresh_from_db()
    assert batch.status == "FAILED"
    assert batch.error_code == "queue_unavailable"


@pytest.mark.django_db
def test_duplicate_employee_numbers_are_review_conflicts(hr_actor, monkeypatch):
    from modules.integration.use_cases import directory_review

    duplicated = snapshot()
    duplicated["users"][1]["employee_no"] = "E-1"
    monkeypatch.setattr(
        directory_review.FeishuContactClient, "organization_snapshot", lambda self: duplicated
    )
    batch = request_directory_sync(hr_actor, enqueue=False)
    build_directory_preview(batch.pk)
    assert directory_batch(hr_actor, batch.pk)["summary"]["conflict"] == 2
    resolve_directory_item(hr_actor, batch.pk, "ou-1", action="IMPORT")
    resolve_directory_item(hr_actor, batch.pk, "ou-2", action="IMPORT")
    with pytest.raises(HttpError) as caught:
        confirm_directory_batch(hr_actor, batch.pk)
    assert caught.value.status_code == 503
    assert not Person.objects.filter(employee_no="E-1").exists()


@pytest.mark.django_db
def test_inactive_feishu_person_cannot_be_imported_even_when_position_is_filled(
    hr_actor, monkeypatch
):
    from modules.integration.use_cases import directory_review

    inactive = snapshot()
    inactive["users"][1].update(employee_no="E-2", status="INACTIVE", job_title="")
    monkeypatch.setattr(
        directory_review.FeishuContactClient, "organization_snapshot", lambda self: inactive
    )
    batch = request_directory_sync(hr_actor, enqueue=False)
    build_directory_preview(batch.pk)
    row = directory_batch(hr_actor, batch.pk)["items"][1]
    assert row["classification"] == "INACTIVE"
    with pytest.raises(HttpError, match="离职"):
        resolve_directory_item(hr_actor, batch.pk, "ou-2", action="IMPORT", position_name="工程师")
    batch.refresh_from_db()
    batch.details["items"][1]["decision"] = "IMPORT"
    batch.save(update_fields=["details"])
    with pytest.raises(HttpError) as caught:
        confirm_directory_batch(hr_actor, batch.pk)
    assert caught.value.status_code == 503
    assert not Person.objects.filter(employee_no="E-2").exists()
