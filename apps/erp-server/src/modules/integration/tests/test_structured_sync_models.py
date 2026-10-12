"""结构化同步约束；使用真实 PostgreSQL，不读写原业务库。"""

from types import SimpleNamespace

import pytest
from django.apps import apps
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.db.models.deletion import ProtectedError

from modules.hr.models import Person
from modules.integration.models import FeishuTenant, IntegrationSyncBatch
from modules.organization.models import FeishuDepartmentMapping, Organization, Position


def model(app, name):
    found = apps.all_models[app].get(name.lower())
    assert found is not None, f"缺少结构化模型 {app}.{name}"
    return found


@pytest.fixture
def sync(db):
    company = Organization.objects.create(
        organization_code="MC",
        organization_name="重庆沐晨人工智能科技有限公司",
        organization_type="COMPANY",
    )
    department = Organization.objects.create(
        organization_code="D1",
        organization_name="数据部",
        company=company,
        parent=company,
    )
    position = Position.objects.create(position_code="P1", position_name="工程师", company=company)
    person = Person.objects.create(employee_no="E1", name="测试人员", company=company)
    assert "tenant_key" in {f.name for f in FeishuTenant._meta.fields}, "租户仍只有 JSON"
    tenant = FeishuTenant.objects.create(tenant_key="tenant-a", name="测试租户")
    config = model("integration", "FeishuSyncConfig").objects.create(
        app_id="cli-a",
        tenant=tenant,
        company=company,
    )
    batch = IntegrationSyncBatch.objects.create(
        config=config,
        tenant=tenant,
        tenant_key="tenant-a",
        app_id="cli-a",
        schema_version=2,
        direction="INBOUND",
        status="PENDING",
    )
    return SimpleNamespace(**locals())


@pytest.mark.django_db
def test_new_sync_models_are_registered_without_duplicate_batch_or_inbox():
    for app, name in [
        ("integration", "FeishuSyncConfig"),
        ("integration", "FeishuPersonMapping"),
        ("integration", "IntegrationSyncItem"),
        ("organization", "FeishuPositionMapping"),
    ]:
        model(app, name)
    assert len([m for m in apps.get_models() if m._meta.db_table == "integration_sync_batch"]) == 1
    assert len([m for m in apps.get_models() if m._meta.db_table == "integration_inbox_event"]) == 1


def test_config_defaults_never_enable_external_side_effects(sync):
    sync.config.full_clean()
    assert sync.config.authority_mode == "INITIALIZING"
    assert not sync.config.read_enabled
    assert not sync.config.writeback_enabled
    assert not sync.config.approval_enabled


@pytest.mark.parametrize("field,value", [("app_id", ""), ("app_id", "  "), ("version", 0)])
def test_config_database_rejects_invalid_identifiers_and_version(sync, field, value):
    with pytest.raises(IntegrityError), transaction.atomic():
        type(sync.config).objects.filter(pk=sync.config.pk).update(**{field: value})


def test_config_company_and_tenant_are_explicit_not_guessed(sync):
    sync.config.company = sync.department
    with pytest.raises(ValidationError):
        sync.config.full_clean()
    sync.config.company = sync.company
    legacy = FeishuTenant.objects.create(details={"tenant_key": "not-trusted"})
    sync.config.tenant = legacy
    with pytest.raises(ValidationError):
        sync.config.full_clean()
    with pytest.raises(IntegrityError), transaction.atomic():
        type(sync.config).objects.filter(pk=sync.config.pk).update(company_id=0)
        connection.check_constraints()  # PostgreSQL 外键延迟到事务结束检查。


def test_config_app_tenant_unique_and_company_delete_protected(sync):
    with pytest.raises(IntegrityError), transaction.atomic():
        type(sync.config).objects.create(app_id="cli-a", tenant=sync.tenant, company=sync.company)
    with pytest.raises(ProtectedError):
        sync.company.delete()


@pytest.mark.parametrize("collision", ["open_id", "user_id", "person"])
def test_person_mapping_external_ids_and_local_person_are_unique_per_app_tenant(sync, collision):
    mapping = model("integration", "FeishuPersonMapping")
    mapping.objects.create(
        app_id="cli-a",
        tenant=sync.tenant,
        person=sync.person,
        open_id="ou-a",
        user_id="u-a",
        employee_no_snapshot="E1",
    )
    other = Person.objects.create(employee_no="E2", name="同名也不匹配", company=sync.company)
    values = dict(
        app_id="cli-a",
        tenant=sync.tenant,
        person=other,
        open_id="ou-b",
        user_id="u-b",
        employee_no_snapshot="E2",
    )
    values[collision] = {"open_id": "ou-a", "user_id": "u-a", "person": sync.person}[collision]
    with pytest.raises(IntegrityError), transaction.atomic():
        mapping.objects.create(**values)
    values.update(app_id="cli-b", person=sync.person, employee_no_snapshot="E1")
    mapping.objects.create(**values)  # 应用隔离，不混用 open_id。


def test_person_mapping_does_not_grant_login_and_rejects_wrong_employee_snapshot(sync):
    mapping = model("integration", "FeishuPersonMapping")(
        app_id="cli-a",
        tenant=sync.tenant,
        person=sync.person,
        open_id="ou-a",
        employee_no_snapshot="E-other",
    )
    with pytest.raises(ValidationError):
        mapping.full_clean()
    mapping.employee_no_snapshot = "E1"
    mapping.full_clean()
    mapping.save()
    assert not apps.get_model("iam", "UserPersonLink").objects.exists()
    assert not apps.get_model("iam", "LoginGrant").objects.exists()
    assert not apps.get_model("iam", "FeishuIdentity").objects.exists()


def test_department_mapping_app_scope_preserves_unresolved_historical_mapping(sync):
    old = FeishuDepartmentMapping.objects.create(
        tenant_key="tenant-a",
        external_id="od-a",
        organization=sync.department,
    )
    assert old.app_id is None
    for app_id in ["cli-a", "cli-b"]:
        row = FeishuDepartmentMapping.objects.create(
            app_id=app_id,
            tenant_key="tenant-a",
            external_id="od-a",
            organization=sync.department,
        )
        row.full_clean()
    with pytest.raises(IntegrityError), transaction.atomic():
        FeishuDepartmentMapping.objects.create(
            app_id="cli-a",
            tenant_key="tenant-a",
            external_id="od-a",
            organization=sync.department,
        )
    with pytest.raises(IntegrityError), transaction.atomic():
        FeishuDepartmentMapping.objects.create(
            tenant_key="tenant-a",
            external_id="od-a",
            organization=sync.department,
        )


def test_same_external_job_title_can_map_to_distinct_local_positions(sync):
    mapping = model("organization", "FeishuPositionMapping")
    other = Position.objects.create(
        position_code="P2", position_name="工程师", company=sync.company
    )
    for position in [sync.position, other]:
        row = mapping.objects.create(
            app_id="cli-a",
            tenant_key="tenant-a",
            position=position,
            external_value="工程师",
            external_value_type="JOB_TITLE",
        )
        row.full_clean()
    with pytest.raises(IntegrityError), transaction.atomic():
        mapping.objects.create(
            app_id="cli-a",
            tenant_key="tenant-a",
            position=other,
            external_value="其他标题",
            external_value_type="JOB_TITLE",
        )


@pytest.mark.parametrize(
    "field,value",
    [
        ("config_id", None),
        ("tenant_id", None),
        ("app_id", ""),
        ("tenant_key", ""),
        ("direction", "UNKNOWN"),
        ("status", "ACTIVE"),
        ("version", 0),
    ],
)
def test_new_batch_database_rejects_legacy_shape(sync, field, value):
    with pytest.raises(IntegrityError), transaction.atomic():
        IntegrationSyncBatch.objects.filter(pk=sync.batch.pk).update(**{field: value})


@pytest.mark.parametrize("field", ["app_id", "tenant", "tenant_key"])
def test_new_batch_must_match_its_config(sync, field):
    value = FeishuTenant.objects.create(tenant_key="tenant-b") if field == "tenant" else "wrong"
    setattr(sync.batch, field, value)
    with pytest.raises(ValidationError):
        sync.batch.full_clean()


def test_item_stable_key_is_unique_within_batch_and_protects_targets(sync):
    item = model("integration", "IntegrationSyncItem")
    values = dict(
        batch=sync.batch,
        item_key="person:ou-a",
        entity_kind="PERSON",
        action="IMPORT",
        person=sync.person,
        external_id="ou-a",
    )
    row = item.objects.create(**values)
    row.full_clean()
    with pytest.raises(IntegrityError), transaction.atomic():
        item.objects.create(**values)
    with pytest.raises(ProtectedError):
        sync.person.delete()
    with pytest.raises(ProtectedError):
        sync.batch.delete()


def test_items_cannot_be_attached_to_historical_json_batch(sync):
    legacy = IntegrationSyncBatch.objects.create(status="CONFIRMED", details={"items": []})
    row = model("integration", "IntegrationSyncItem")(
        batch=legacy,
        item_key="person:ou-a",
        entity_kind="PERSON",
        action="IMPORT",
    )
    with pytest.raises(ValidationError):
        row.full_clean()


def test_item_target_kind_and_company_must_match(sync):
    row = model("integration", "IntegrationSyncItem")(
        batch=sync.batch,
        item_key="person:ou-a",
        entity_kind="PERSON",
        action="IMPORT",
        organization=sync.department,
    )
    with pytest.raises(ValidationError):
        row.full_clean()
    row.organization = None
    row.person = Person.objects.create(employee_no="E-other", name="未知归属")
    with pytest.raises(ValidationError):
        row.full_clean()


@pytest.mark.parametrize("field,value", [("status", "TYPO"), ("item_key", ""), ("version", 0)])
def test_item_database_rejects_unknown_state_or_unstable_key(sync, field, value):
    item = model("integration", "IntegrationSyncItem")
    row = item.objects.create(
        batch=sync.batch, item_key="person:ou-a", entity_kind="PERSON", action="IMPORT"
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        item.objects.filter(pk=row.pk).update(**{field: value})


def test_failure_links_batch_item_and_verified_event_without_replacing_json(sync):
    row = model("integration", "IntegrationSyncItem").objects.create(
        batch=sync.batch,
        item_key="person:ou-a",
        entity_kind="PERSON",
        action="IMPORT",
    )
    failure = model("integration", "IntegrationSyncFailure")(
        batch=sync.batch,
        item=row,
        attempt_no=1,
        error_code="identity_conflict",
        retryable=False,
    )
    failure.full_clean()
    failure.save()
    failure.batch = IntegrationSyncBatch.objects.create(status="PREVIEW")
    with pytest.raises(ValidationError):
        failure.full_clean()
    failure.batch = sync.batch
    failure.event = model("integration", "IntegrationInboxEvent").objects.create(
        event_id="untrusted"
    )
    with pytest.raises(ValidationError):
        failure.full_clean()
