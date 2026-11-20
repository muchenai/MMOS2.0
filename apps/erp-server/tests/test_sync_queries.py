"""跨模块同步范围在搜索/计数/分页前应用；快照不能成为授权或泄露旁路。"""

from types import SimpleNamespace

import pytest
from django.test import Client
from django.utils import timezone

from granular_helpers import (
    activate_granular_permissions,
    attach_company_fixture,
    create_ready_actor,
    grant_operation,
)
from modules.hr.models import EmploymentAssignment, Person
from modules.iam.models import FeishuIdentity, User
from modules.integration import services
from modules.integration.models import (
    FeishuSyncConfig,
    FeishuTenant,
    IntegrationSyncBatch,
    IntegrationSyncItem,
)
from modules.organization.models import Organization

pytestmark = pytest.mark.django_db
BASE = "/api/v1/integrations/feishu/directory/batches"


@pytest.fixture
def sync_roster(settings):
    # TransactionTestCase flush 不会重跑数据迁移；显式恢复本夹具所需的目录权限。
    # 不自动授予任何主体权限，真实授权仍由各测试建立。
    from django.contrib.auth.models import Permission
    from django.contrib.contenttypes.models import ContentType

    from modules.iam.permission_catalog import BUSINESS_CATALOG
    from modules.integration.models import ApprovalExecutionPolicy, FeishuOutingTestRequest

    content_type = ContentType.objects.get_for_model(IntegrationSyncBatch)
    for code, definition in BUSINESS_CATALOG.items():
        if code.startswith("integration."):
            model = {
                "integration.configure_hr_approvals": ApprovalExecutionPolicy,
                "integration.submit_outing_approval": FeishuOutingTestRequest,
            }.get(code)
            permission_type = ContentType.objects.get_for_model(model) if model else content_type
            Permission.objects.get_or_create(
                content_type=permission_type,
                codename=code.split(".", 1)[1],
                defaults={"name": definition.name},
            )
    Permission.objects.get_or_create(
        content_type=ContentType.objects.get_for_model(User),
        codename="provision_directory_accounts",
        defaults={"name": BUSINESS_CATALOG["iam.provision_directory_accounts"].name},
    )
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="sync-query")
    company = attach_company_fixture(person)
    other = Organization.objects.create(
        organization_code="sync-other",
        organization_name="隐藏部门",
        company=company,
        parent=company,
    )
    outsider = Person.objects.create(
        employee_no="hidden-worker", name="隐藏姓名", company=company, organization=other
    )
    EmploymentAssignment.objects.create(
        person=outsider, company=company, organization=other, effective_from=timezone.localdate()
    )
    tenant = FeishuTenant.objects.create(tenant_key="test-tenant", name="测试租户")
    config = FeishuSyncConfig.objects.create(
        app_id="granular-tests", tenant=tenant, company=company
    )
    batch = IntegrationSyncBatch.objects.create(
        schema_version=2,
        config=config,
        tenant=tenant,
        app_id=config.app_id,
        tenant_key=tenant.tenant_key,
        direction="INBOUND",
        status="PREVIEW",
        details={"token": "must-not-leak", "summary": {"total": 999}},
        requested_by=actor,
    )
    items = [
        IntegrationSyncItem.objects.create(
            batch=batch,
            entity_kind="PERSON",
            item_key=key,
            person=p,
            external_id=key,
            action="KEEP",
            status="READY",
            after_snapshot={"phone": "must-not-leak"},
        )
        for key, p in [("visible", person), ("hidden", outsider), ("unmapped", None)]
    ]
    hidden_batch = IntegrationSyncBatch.objects.create(
        schema_version=2,
        config=config,
        tenant=tenant,
        app_id=config.app_id,
        tenant_key=tenant.tenant_key,
        direction="INBOUND",
        status="FAILED",
    )
    IntegrationSyncItem.objects.create(
        batch=hidden_batch,
        entity_kind="PERSON",
        item_key="hidden-only",
        person=outsider,
        action="KEEP",
    )
    legacy = IntegrationSyncBatch.objects.create(
        tenant_key=tenant.tenant_key, details={"secret": "must-not-leak"}
    )
    client = Client()
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    return SimpleNamespace(**locals())


def allow(r, sync_scope="department", people_scope="department"):
    grant_operation(r.person, "integration.view_sync", sync_scope)
    grant_operation(r.person, "hr.view_people", people_scope)


@pytest.mark.django_db(transaction=True)
def test_fixture_restores_independent_account_definition_without_granting_it(request):
    from django.contrib.auth.models import Permission

    from modules.iam.models import PermissionScope

    # 等效模拟 flush 后只通过数据迁移注册的权限缺失；不重跑/改写历史迁移。
    Permission.objects.filter(
        content_type__app_label="iam", codename="provision_directory_accounts"
    ).delete()
    request.getfixturevalue("sync_roster")
    assert (
        Permission.objects.filter(
            content_type__app_label="iam", codename="provision_directory_accounts"
        ).count()
        == 1
    )
    assert not PermissionScope.objects.filter(
        permission__codename="provision_directory_accounts"
    ).exists()


def test_batch_list_filters_before_pagination(sync_roster):
    r = sync_roster
    allow(r)
    response = r.client.get(BASE, {"limit": 1, "offset": 0})
    assert response.status_code == 200
    assert [row["id"] for row in response.json()] == [r.batch.pk]
    assert response.json()[0]["summary"] == {"READY": 1}
    assert "must-not-leak" not in response.content.decode()
    assert r.client.get(BASE, {"offset": 1}).json() == []


def test_item_search_and_total_only_include_intersection(sync_roster):
    r = sync_roster
    allow(r, "all", "department")
    response = r.client.get(f"{BASE}/{r.batch.pk}/items", {"limit": 1})
    assert response.status_code == 200
    assert response.json()["total"] == 1
    assert response.json()["items"][0]["id"] == r.items[0].pk
    assert "after_snapshot" not in response.content.decode()
    assert r.client.get(f"{BASE}/{r.batch.pk}/items", {"q": "隐藏"}).json()["total"] == 0
    assert (
        r.client.get(f"{BASE}/{r.batch.pk}/items", {"q": r.person.employee_no}).json()["total"] == 1
    )


@pytest.mark.parametrize("scope", ["department", "department_tree", "departments", "people"])
def test_sync_scope_is_not_collapsed_to_all(sync_roster, scope):
    r = sync_roster
    grant = grant_operation(r.person, "integration.view_sync", scope)
    if scope == "departments":
        grant.departments.add(r.person.organization)
    if scope == "people":
        grant.people.add(r.person)
    grant_operation(r.person, "hr.view_people")
    response = r.client.get(f"{BASE}/{r.batch.pk}/items")
    assert response.status_code == 200
    assert response.json()["total"] == 1


def test_deny_overrides_all_and_masks_unknown_items(sync_roster):
    r = sync_roster
    allow(r, "all", "all")
    deny = grant_operation(r.person, "integration.view_sync", "people", effect="deny")
    deny.people.add(r.outsider)
    response = r.client.get(f"{BASE}/{r.batch.pk}/items")
    assert response.status_code == 200
    assert response.json()["total"] == 1
    assert r.client.get(f"{BASE}/{r.hidden_batch.pk}").status_code == 404
    assert r.client.get(f"{BASE}/{r.legacy.pk}").status_code == 404


def test_full_scope_can_read_unmapped_and_legacy_metadata_not_json(sync_roster):
    r = sync_roster
    allow(r, "all", "all")
    grant_operation(r.person, "organization.view_departments")
    grant_operation(r.person, "organization.view_positions")
    response = r.client.get(f"{BASE}/{r.legacy.pk}")
    assert response.status_code == 200
    assert response.json()["schema_version"] == 1
    assert response.json()["items"] == []
    assert response.json()["read_only"] is True
    assert "must-not-leak" not in response.content.decode()
    assert r.client.get(f"{BASE}/{r.batch.pk}/items").json()["total"] == 3


def test_foreign_application_and_tenant_are_not_visible(sync_roster):
    r = sync_roster
    allow(r, "all", "all")
    grant_operation(r.person, "organization.view_departments")
    grant_operation(r.person, "organization.view_positions")
    foreign_app = IntegrationSyncBatch.objects.create(
        tenant_key=r.tenant.tenant_key,
        app_id="other-app",
        schema_version=1,
    )
    foreign_tenant = IntegrationSyncBatch.objects.create(
        tenant_key="other-tenant",
        app_id=r.config.app_id,
        schema_version=1,
    )
    assert r.client.get(f"{BASE}/{foreign_app.pk}").status_code == 404
    assert r.client.get(f"{BASE}/{foreign_tenant.pk}").status_code == 404


def test_sync_and_domain_permissions_are_both_required(sync_roster):
    r = sync_roster
    assert r.client.get(BASE).status_code == 403
    grant_operation(r.person, "integration.view_sync")
    assert r.client.get(BASE).json() == []
    assert r.client.get(f"{BASE}/{r.batch.pk}").status_code == 404
    grant = grant_operation(r.person, "hr.view_people")
    assert r.client.get(f"{BASE}/{r.batch.pk}").status_code == 200
    grant.is_active = False
    grant.save()
    assert r.client.get(f"{BASE}/{r.batch.pk}").status_code == 404


@pytest.mark.parametrize(
    "params", [{"limit": 0}, {"limit": 101}, {"offset": -1}, {"q": "x" * 129}, {"status": "BOGUS"}]
)
def test_invalid_query_rejected(sync_roster, params):
    r = sync_roster
    allow(r)
    assert r.client.get(f"{BASE}/{r.batch.pk}/items", params).status_code == 422


@pytest.mark.parametrize("kind", ["item", "department", "accounts", "confirm", "request", "worker"])
def test_legacy_writes_are_retired_without_side_effects(sync_roster, kind):
    from ninja.errors import HttpError

    r = sync_roster
    # 即使超级管理员也不能执行旧 JSON 写协议。
    r.actor.is_superuser = True
    r.actor.save()
    before = (IntegrationSyncBatch.objects.count(), r.legacy.details.copy())
    calls = {
        "item": lambda: services.resolve_directory_item(
            r.actor, r.legacy.pk, "ou-x", action="SKIP"
        ),
        "department": lambda: services.resolve_directory_department(
            r.actor, r.legacy.pk, "od-x", action="USE", organization_id=r.person.organization_id
        ),
        "accounts": lambda: services.confirm_directory_accounts(r.actor, r.legacy.pk),
        "confirm": lambda: services.confirm_directory_batch(r.actor, r.legacy.pk),
        "request": lambda: services.request_directory_sync(r.actor, enqueue=False),
        "worker": lambda: services.build_directory_preview(r.legacy.pk),
    }
    with pytest.raises(HttpError) as caught:
        calls[kind]()
    assert caught.value.status_code == 503
    r.legacy.refresh_from_db()
    assert (IntegrationSyncBatch.objects.count(), r.legacy.details) == before
