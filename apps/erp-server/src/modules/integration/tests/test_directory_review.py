"""退役 JSON 协议的零副作用与历史分类证据；不模拟生产同步完成。"""

from unittest.mock import Mock

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.http import Http404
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
from modules.integration.tests.legacy_directory_review import _review_rows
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


def retired(call):
    with pytest.raises(HttpError) as caught:
        call()
    assert caught.value.status_code == 503


@pytest.mark.django_db
def test_first_batch_requires_review_and_confirmation_without_login_grant(hr_actor):
    _, items = _review_rows(snapshot(), "tenant-a")
    assert items[1]["classification"] == "MISSING" and items[1]["decision"] == "REVIEW"
    retired(lambda: request_directory_sync(hr_actor, enqueue=False))
    assert not IntegrationSyncBatch.objects.exists()
    assert not Person.objects.exists() and not EmploymentAssignment.objects.exists()
    assert not Organization.objects.exists()


@pytest.mark.django_db
def test_later_batch_is_diff_only_and_preserves_manual_person_data(hr_actor):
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
    departments, items = _review_rows(changed, "tenant-a")
    assert departments[0]["classification"] == "DIFF"
    assert items[0]["classification"] == "DIFF"
    batch = IntegrationSyncBatch.objects.create(
        tenant_key="tenant-a",
        status="PREVIEW",
        details={"items": items, "departments": departments},
    )
    retired(lambda: confirm_directory_batch(hr_actor, batch.pk))
    person.refresh_from_db()
    batch.refresh_from_db()
    assert person.name == "人工维护姓名"
    assert batch.status == "PREVIEW" and batch.details["items"] == items


@pytest.mark.django_db
def test_sync_denies_unprivileged_actor_and_does_not_write(hr_actor):
    actor = get_user_model().objects.create_user(username="ordinary", password="unused")
    # 退役入口对有效用户统一返回 503，不泄露批次，也不因旧权限创建记录。
    retired(lambda: request_directory_sync(actor, enqueue=False))
    actor.is_active = False
    actor.save()
    with pytest.raises(PermissionDenied):
        request_directory_sync(actor, enqueue=False)
    assert not IntegrationSyncBatch.objects.exists() and not Organization.objects.exists()


@pytest.mark.django_db
def test_batch_detail_is_limited_to_configured_tenant(hr_actor):
    hidden = IntegrationSyncBatch.objects.create(tenant_key="tenant-b", status="PREVIEW")
    visible = IntegrationSyncBatch.objects.create(tenant_key="tenant-a", status="PREVIEW")
    # 即使是超级管理员，也只能看到已配置租户的历史批次；精确对象范围另由 test_sync_queries 验证。
    assert directory_batch(hr_actor, visible.pk)["id"] == visible.pk
    with pytest.raises(Http404):
        directory_batch(hr_actor, hidden.pk)


@pytest.mark.django_db
def test_failed_upstream_keeps_batch_for_observation(hr_actor, monkeypatch):
    from modules.integration.feishu.contact_client import FeishuContactClient
    from modules.integration.feishu.oauth_client import FeishuError

    upstream = Mock(side_effect=FeishuError("feishu_unavailable"))
    monkeypatch.setattr(FeishuContactClient, "organization_snapshot", upstream)
    batch = IntegrationSyncBatch.objects.create(
        tenant_key="tenant-a", status="FAILED", error_code="feishu_unavailable"
    )
    retired(lambda: build_directory_preview(batch.pk))
    upstream.assert_not_called()
    batch.refresh_from_db()
    assert batch.status == "FAILED" and batch.error_code == "feishu_unavailable"


@pytest.mark.django_db
def test_unexpected_snapshot_failure_does_not_leave_batch_running(hr_actor, monkeypatch):
    from modules.integration.feishu.contact_client import FeishuContactClient

    upstream = Mock(side_effect=RuntimeError("unexpected client failure"))
    monkeypatch.setattr(FeishuContactClient, "organization_snapshot", upstream)
    batch = IntegrationSyncBatch.objects.create(tenant_key="tenant-a", status="PREVIEW")
    retired(lambda: build_directory_preview(batch.pk))
    upstream.assert_not_called()
    batch.refresh_from_db()
    assert batch.status == "PREVIEW" and not batch.error_code


@pytest.mark.django_db(transaction=True)
def test_queue_failure_is_visible_on_batch(hr_actor, monkeypatch):
    from modules.integration.tasks import build_directory_preview_task

    queue = Mock(side_effect=RuntimeError("broker is unavailable"))
    retry = Mock()
    monkeypatch.setattr(build_directory_preview_task, "delay", queue)
    monkeypatch.setattr(build_directory_preview_task, "retry", retry)
    retired(lambda: request_directory_sync(hr_actor))
    retired(lambda: build_directory_preview_task.run(1))
    queue.assert_not_called()
    retry.assert_not_called()
    assert not IntegrationSyncBatch.objects.exists()


@pytest.mark.django_db
def test_duplicate_employee_numbers_are_review_conflicts(hr_actor):
    duplicated = snapshot()
    duplicated["users"][1]["employee_no"] = "E-1"
    _, items = _review_rows(duplicated, "tenant-a")
    assert [row["classification"] for row in items] == ["CONFLICT", "CONFLICT"]
    # 即使有人在历史 JSON 中手填 IMPORT，也不能变成写入凭据。
    for item in items:
        item["decision"] = "IMPORT"
    batch = IntegrationSyncBatch.objects.create(
        tenant_key="tenant-a", status="PREVIEW", details={"items": items}
    )
    retired(lambda: confirm_directory_batch(hr_actor, batch.pk))
    assert not Person.objects.filter(employee_no="E-1").exists()


@pytest.mark.django_db
def test_inactive_feishu_person_cannot_be_imported_even_when_position_is_filled(hr_actor):
    inactive = snapshot()
    inactive["users"][1].update(employee_no="E-2", status="INACTIVE", job_title="")
    _, items = _review_rows(inactive, "tenant-a")
    assert items[1]["classification"] == "INACTIVE" and items[1]["decision"] == "SKIP"
    batch = IntegrationSyncBatch.objects.create(
        tenant_key="tenant-a", status="PREVIEW", details={"items": items}
    )
    retired(
        lambda: resolve_directory_item(
            hr_actor, batch.pk, "ou-2", action="IMPORT", position_name="工程师"
        )
    )
    retired(lambda: confirm_directory_batch(hr_actor, batch.pk))
    batch.refresh_from_db()
    assert batch.details["items"] == items
    assert not Person.objects.filter(employee_no="E-2").exists()


@pytest.mark.django_db
def test_recent_directory_batches_supports_status_and_created_date_filters(settings):
    from datetime import date, datetime
    from zoneinfo import ZoneInfo

    from django.contrib.auth.models import Permission
    from django.contrib.contenttypes.models import ContentType
    from tests.granular_helpers import (
        activate_granular_permissions,
        attach_company_fixture,
        create_ready_actor,
        grant_operation,
    )

    from modules.integration.models import FeishuSyncConfig, FeishuTenant
    from modules.integration.services import recent_directory_batches

    activate_granular_permissions()
    Permission.objects.get_or_create(
        content_type=ContentType.objects.get_for_model(IntegrationSyncBatch),
        codename="view_sync",
        defaults={"name": "查看飞书同步"},
    )
    actor, person = create_ready_actor(settings, suffix="dir-batch")
    company = attach_company_fixture(person)
    for op in (
        "integration.view_sync",
        "hr.view_people",
        "organization.view_departments",
        "organization.view_positions",
    ):
        grant_operation(person, op)

    tenant = FeishuTenant.objects.create(tenant_key="test-tenant", name="测试租户")
    config = FeishuSyncConfig.objects.create(
        app_id=settings.FEISHU_CLIENT_ID, tenant=tenant, company=company
    )
    b1 = IntegrationSyncBatch.objects.create(
        schema_version=2,
        config=config,
        tenant=tenant,
        app_id=config.app_id,
        tenant_key=tenant.tenant_key,
        direction="INBOUND",
        status="SUCCEEDED",
    )
    b2 = IntegrationSyncBatch.objects.create(
        schema_version=2,
        config=config,
        tenant=tenant,
        app_id=config.app_id,
        tenant_key=tenant.tenant_key,
        direction="INBOUND",
        status="FAILED",
    )
    IntegrationSyncBatch.objects.filter(pk=b1.pk).update(
        created_at=datetime(2026, 12, 1, 10, 0, tzinfo=ZoneInfo("Asia/Shanghai"))
    )
    IntegrationSyncBatch.objects.filter(pk=b2.pk).update(
        created_at=datetime(2026, 12, 5, 10, 0, tzinfo=ZoneInfo("Asia/Shanghai"))
    )

    by_status = recent_directory_batches(actor, status="FAILED")
    assert [row["id"] for row in by_status] == [b2.pk]

    by_date = recent_directory_batches(
        actor, created_from=date(2026, 12, 1), created_to=date(2026, 12, 2)
    )
    assert [row["id"] for row in by_date] == [b1.pk]

    with pytest.raises(HttpError):
        recent_directory_batches(
            actor, created_from=date(2026, 12, 6), created_to=date(2026, 12, 5)
        )
