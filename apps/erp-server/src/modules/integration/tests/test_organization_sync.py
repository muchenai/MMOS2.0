from datetime import timedelta

import pytest
from django.core.exceptions import PermissionDenied
from django.utils import timezone

from modules.hr.models import Person
from modules.iam.models import User
from modules.integration import models, services, tasks
from modules.integration.feishu.oauth_client import FeishuError
from modules.organization.models import Organization, Position


@pytest.fixture
def actor(db, settings):
    settings.FEISHU_CLIENT_ID = "org-push-app"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["org-push-tenant"]
    return User.objects.create_user(username="org-push-admin", is_superuser=True)


@pytest.fixture
def mapped_organization(db):
    company = Organization.objects.create(
        organization_code="COMPANY", organization_name="总公司", organization_type="COMPANY"
    )
    department = Organization.objects.create(
        organization_code="HR", organization_name="人事处", parent=company
    )
    other = Organization.objects.create(
        organization_code="IT", organization_name="技术处", parent=company
    )
    position = Position.objects.create(
        position_code="P-1", position_name="招聘专员", organization=company
    )
    person = Person.objects.create(
        employee_no="E-1", name="张三", organization=department, position=position
    )
    app_id = "org-push-app"
    tenant_key = "org-push-tenant"
    models.OrganizationExternalMap.objects.create(
        app_id=app_id,
        tenant_key=tenant_key,
        kind="DEPARTMENT",
        external_id="od-hr",
        internal_id=department.pk,
        last_pushed={"name": "人事处", "parent_department_id": "0"},
    )
    models.OrganizationExternalMap.objects.create(
        app_id=app_id,
        tenant_key=tenant_key,
        kind="DEPARTMENT",
        external_id="od-it",
        internal_id=other.pk,
        last_pushed={"name": "技术处", "parent_department_id": "0"},
    )
    models.OrganizationExternalMap.objects.create(
        app_id=app_id,
        tenant_key=tenant_key,
        kind="POSITION",
        company_id=company.pk,
        external_id="jt-1",
        internal_id=position.pk,
        last_pushed={"name": "招聘专员"},
    )
    models.OrganizationExternalMap.objects.create(
        app_id=app_id,
        tenant_key=tenant_key,
        kind="PERSON",
        external_id="ou-1",
        internal_id=person.pk,
        last_pushed={"department_ids": ["od-hr"], "job_title": "招聘专员"},
    )
    models.OrganizationSyncConfig.objects.create(
        app_id=app_id,
        tenant_key=tenant_key,
        mode="ERP",
        company_roots={"od-hr": company.pk, "od-it": company.pk},
    )
    return company, department, other, position, person


@pytest.mark.django_db
def test_cutover_requires_applied_import_batch(actor):
    batch = models.OrganizationSyncBatch.objects.create(
        app_id="org-push-app",
        tenant_key="org-push-tenant",
        direction="IMPORT",
        status="PREVIEWED",
        company_roots={"od-hr": 1},
    )

    with pytest.raises(ValueError, match="import_not_applied"):
        services.activate_erp_source(actor, batch.pk)

    assert not models.OrganizationSyncConfig.objects.exists()


@pytest.mark.django_db
def test_push_preview_captures_department_and_person_changes(actor, mapped_organization):
    _, department, other, _, person = mapped_organization
    department.organization_name = "人力资源部"
    department.save(update_fields=["organization_name"])
    person.organization = other
    person.save(update_fields=["organization"])

    preview = services.preview_organization_push(actor)

    assert preview["status"] == "PREVIEWED"
    assert preview["counts"] == {"departments": 1, "people": 1}
    assert any(item["before"]["name"] == "人事处" for item in preview["items"])
    assert set(
        models.OrganizationSyncItem.objects.filter(batch_id=preview["batch_id"]).values_list(
            "kind", flat=True
        )
    ) == {"DEPARTMENT", "PERSON"}


class FakeFeishu:
    def __init__(self):
        self.departments = {
            "od-hr": {"open_department_id": "od-hr", "name": "人事处", "parent_department_id": "0"},
            "od-it": {"open_department_id": "od-it", "name": "技术处", "parent_department_id": "0"},
        }
        self.users = {
            "ou-1": {
                "open_id": "ou-1",
                "department_ids": ["od-hr", "od-secondary"],
                "job_title": "招聘专员",
            }
        }
        self.patches = []

    def get_department(self, external_id):
        return self.departments[external_id]

    def patch_department(self, external_id, payload):
        self.patches.append(("DEPARTMENT", external_id, payload))
        self.departments[external_id].update(payload)
        return self.departments[external_id]

    def get_user(self, open_id):
        return self.users[open_id]

    def patch_user(self, open_id, payload):
        self.patches.append(("PERSON", open_id, payload))
        self.users[open_id].update(payload)
        return self.users[open_id]

    def create_department(self, payload):
        external_id = f"od-created-{len(self.departments)}"
        created = {"open_department_id": external_id, **payload}
        self.departments[external_id] = created
        self.patches.append(("CREATE_DEPARTMENT", external_id, payload))
        return created

    def get_department_by_custom_id(self, custom_id):
        return next(
            (row for row in self.departments.values() if row.get("department_id") == custom_id),
            None,
        )


@pytest.mark.django_db
def test_push_replaces_only_primary_department_and_is_idempotent(actor, mapped_organization):
    _, department, other, _, person = mapped_organization
    department.organization_name = "人力资源部"
    department.save(update_fields=["organization_name"])
    person.organization = other
    person.save(update_fields=["organization"])
    preview = services.preview_organization_push(actor)
    services.confirm_organization_push(actor, preview["batch_id"], preview["version"])
    fake = FakeFeishu()

    first = services.run_organization_push(preview["batch_id"], client=fake)
    second = services.run_organization_push(preview["batch_id"], client=fake)

    assert first == second == {"status": "SUCCESS", "succeeded": 2, "conflicted": 0, "failed": 0}
    assert fake.users["ou-1"]["department_ids"] == ["od-it", "od-secondary"]
    assert len(fake.patches) == 2
    assert models.OrganizationExternalMap.objects.get(kind="PERSON").last_pushed == {
        "department_ids": ["od-it"],
        "job_title": "招聘专员",
    }


@pytest.mark.django_db
def test_unexpected_push_error_becomes_visible_failed_item(actor, mapped_organization):
    _, department, _, _, _ = mapped_organization
    department.organization_name = "人力资源部"
    department.save(update_fields=["organization_name"])
    preview = services.preview_organization_push(actor)
    services.confirm_organization_push(actor, preview["batch_id"], preview["version"])
    fake = FakeFeishu()

    def broken_read(_external_id):
        raise RuntimeError("unexpected-adapter-failure")

    fake.get_department = broken_read
    result = services.run_organization_push(preview["batch_id"], client=fake)

    assert result["status"] == "FAILED"
    item = models.OrganizationSyncItem.objects.get(batch_id=preview["batch_id"])
    assert (item.status, item.error_code) == ("FAILED", "internal_error")


@pytest.mark.django_db
def test_external_department_drift_is_conflict_without_overwrite(actor, mapped_organization):
    _, department, _, _, _ = mapped_organization
    department.organization_name = "人力资源部"
    department.save(update_fields=["organization_name"])
    preview = services.preview_organization_push(actor)
    services.confirm_organization_push(actor, preview["batch_id"], preview["version"])
    fake = FakeFeishu()
    fake.departments["od-hr"]["name"] = "飞书管理员改名"

    result = services.run_organization_push(preview["batch_id"], client=fake)

    assert result["status"] == "CONFLICT"
    assert not fake.patches
    assert (
        models.OrganizationSyncItem.objects.get(batch_id=preview["batch_id"]).status == "CONFLICT"
    )


@pytest.mark.django_db
def test_queued_push_does_not_publish_stale_erp_department(actor, mapped_organization):
    _, department, _, _, _ = mapped_organization
    department.organization_name = "人力资源部"
    department.save(update_fields=["organization_name"])
    preview = services.preview_organization_push(actor)
    services.confirm_organization_push(actor, preview["batch_id"], preview["version"])
    department.organization_name = "组织发展部"
    department.save(update_fields=["organization_name"])
    fake = FakeFeishu()

    result = services.run_organization_push(preview["batch_id"], client=fake)

    assert result["status"] == "CONFLICT"
    assert fake.patches == []
    item = models.OrganizationSyncItem.objects.get(batch_id=preview["batch_id"])
    assert item.error_code == "erp_state_changed"
    department.refresh_from_db()
    assert department.organization_name == "组织发展部"


@pytest.mark.django_db
def test_new_erp_department_is_created_once_with_deterministic_id(actor, mapped_organization):
    _, parent, _, _, _ = mapped_organization
    child = Organization.objects.create(
        organization_code="HR-CHILD", organization_name="培训组", parent=parent
    )
    preview = services.preview_organization_push(actor)
    assert preview["status"] == "PREVIEWED"
    services.confirm_organization_push(actor, preview["batch_id"], preview["version"])
    fake = FakeFeishu()

    result = services.run_organization_push(preview["batch_id"], client=fake)

    assert result["status"] == "SUCCESS"
    mapping = models.OrganizationExternalMap.objects.get(kind="DEPARTMENT", internal_id=child.pk)
    assert mapping.external_id.startswith("od-created-")
    assert len([item for item in fake.patches if item[0] == "CREATE_DEPARTMENT"]) == 1
    assert fake.patches[0][2]["department_id"].startswith("erp-")


@pytest.mark.django_db
def test_new_nested_departments_push_parent_before_child(actor, mapped_organization):
    _, parent, _, _, _ = mapped_organization
    new_parent = Organization.objects.create(
        organization_code="HR-TRAIN", organization_name="培训中心", parent=parent
    )
    Organization.objects.create(
        organization_code="HR-TRAIN-1", organization_name="培训一组", parent=new_parent
    )

    preview = services.preview_organization_push(actor)

    assert preview["status"] == "PREVIEWED"
    assert preview["counts"]["departments"] == 2
    services.confirm_organization_push(actor, preview["batch_id"], preview["version"])
    fake = FakeFeishu()
    result = services.run_organization_push(preview["batch_id"], client=fake)
    created = [item for item in fake.patches if item[0] == "CREATE_DEPARTMENT"]
    assert result["status"] == "SUCCESS"
    assert len(created) == 2
    assert created[1][2]["parent_department_id"] == created[0][1]


@pytest.mark.django_db
def test_new_department_is_pushed_before_employee_transfer(actor, mapped_organization):
    company, _, _, _, person = mapped_organization
    target = Organization.objects.create(
        organization_code="NEW", organization_name="新部门", parent=company
    )
    person.organization = target
    person.save(update_fields=["organization"])
    preview = services.preview_organization_push(actor)
    assert preview["status"] == "PREVIEWED"
    assert preview["counts"] == {"departments": 1, "people": 1}
    services.confirm_organization_push(actor, preview["batch_id"], preview["version"])
    fake = FakeFeishu()

    result = services.run_organization_push(preview["batch_id"], client=fake)

    assert result["status"] == "SUCCESS"
    created = models.OrganizationExternalMap.objects.get(kind="DEPARTMENT", internal_id=target.pk)
    assert fake.users["ou-1"]["department_ids"] == [created.external_id, "od-secondary"]


@pytest.mark.django_db
def test_new_position_is_mapped_after_employee_title_write(actor, mapped_organization):
    company, _, _, _, person = mapped_organization
    position = Position.objects.create(
        position_code="NEW-P", position_name="组织顾问", organization=company
    )
    person.position = position
    person.save(update_fields=["position"])
    preview = services.preview_organization_push(actor)
    assert preview["status"] == "PREVIEWED"
    fake = FakeFeishu()
    fake.titles = [{"job_title_id": "jt-existing", "name": "招聘专员", "status": True}]

    def list_titles():
        return fake.titles

    def patch_title(open_id, payload):
        fake.users[open_id].update(payload)
        fake.titles.append({"job_title_id": "jt-new", "name": "组织顾问", "status": True})
        return fake.users[open_id]

    fake.list_job_titles = list_titles
    fake.patch_user = patch_title
    services.confirm_organization_push(actor, preview["batch_id"], preview["version"])
    result = services.run_organization_push(preview["batch_id"], client=fake)

    assert result["status"] == "SUCCESS"
    assert fake.users["ou-1"]["job_title"] == "组织顾问"
    assert (
        models.OrganizationExternalMap.objects.get(
            kind="POSITION", internal_id=position.pk
        ).external_id
        == "jt-new"
    )


@pytest.mark.django_db
def test_unmapped_existing_feishu_title_requires_human_mapping(actor, mapped_organization):
    company, _, _, _, person = mapped_organization
    position = Position.objects.create(
        position_code="NEW-P", position_name="组织顾问", organization=company
    )
    person.position = position
    person.save(update_fields=["position"])
    preview = services.preview_organization_push(actor)
    services.confirm_organization_push(actor, preview["batch_id"], preview["version"])
    fake = FakeFeishu()
    fake.list_job_titles = lambda: [
        {"job_title_id": "jt-unowned", "name": "组织顾问", "status": True}
    ]

    result = services.run_organization_push(preview["batch_id"], client=fake)

    assert result["status"] == "CONFLICT"
    assert fake.patches == []
    assert not models.OrganizationExternalMap.objects.filter(
        kind="POSITION", internal_id=position.pk
    ).exists()


@pytest.mark.django_db
def test_hr_can_explicitly_link_existing_unique_feishu_title(actor, mapped_organization):
    company, _, _, _, person = mapped_organization
    position = Position.objects.create(
        position_code="NEW-P", position_name="组织顾问", organization=company
    )
    person.position = position
    person.save(update_fields=["position"])
    fake = FakeFeishu()
    fake.list_job_titles = lambda: [
        {"job_title_id": "jt-existing", "name": "组织顾问", "status": True}
    ]

    linked = services.link_existing_feishu_job_title(
        actor, position.pk, "jt-existing", client=fake
    )
    preview = services.preview_organization_push(actor)
    services.confirm_organization_push(actor, preview["batch_id"], preview["version"])
    result = services.run_organization_push(preview["batch_id"], client=fake)

    assert linked["job_title_id"] == "jt-existing"
    assert result["status"] == "SUCCESS"
    assert fake.users["ou-1"]["job_title"] == "组织顾问"


@pytest.mark.django_db
def test_title_link_rejects_name_mismatch_or_ambiguity(actor, mapped_organization):
    company, _, _, _, _ = mapped_organization
    position = Position.objects.create(
        position_code="NEW-P", position_name="组织顾问", organization=company
    )
    fake = FakeFeishu()
    fake.list_job_titles = lambda: [
        {"job_title_id": "jt-wrong", "name": "另一职位", "status": True},
        {"job_title_id": "jt-1", "name": "组织顾问", "status": True},
        {"job_title_id": "jt-2", "name": "组织顾问", "status": True},
    ]

    with pytest.raises(ValueError, match="job_title_ambiguous"):
        services.link_existing_feishu_job_title(actor, position.pk, "jt-1", client=fake)
    assert not models.OrganizationExternalMap.objects.filter(
        kind="POSITION", internal_id=position.pk
    ).exists()


@pytest.mark.django_db
def test_title_link_requires_permission_and_exact_unclaimed_id(actor, mapped_organization):
    company, _, _, _, _ = mapped_organization
    position = Position.objects.create(
        position_code="NEW-P", position_name="组织顾问", organization=company
    )
    fake = FakeFeishu()
    fake.list_job_titles = lambda: [
        {"job_title_id": "jt-existing", "name": "组织顾问", "status": True}
    ]
    outsider = User.objects.create_user(username="no-org-access")

    with pytest.raises(PermissionDenied):
        services.link_existing_feishu_job_title(outsider, position.pk, "jt-existing", client=fake)
    with pytest.raises(ValueError, match="job_title_mismatch"):
        services.link_existing_feishu_job_title(actor, position.pk, "jt-other", client=fake)
    services.link_existing_feishu_job_title(actor, position.pk, "jt-existing", client=fake)
    other = Position.objects.create(
        position_code="OTHER-P", position_name="组织顾问", organization=company
    )
    with pytest.raises(ValueError, match="job_title_mapping_conflict"):
        services.link_existing_feishu_job_title(actor, other.pk, "jt-existing", client=fake)


@pytest.mark.django_db
def test_title_link_allows_same_feishu_title_for_a_different_company(actor, mapped_organization):
    company, _, _, _, _ = mapped_organization
    other_company = Organization.objects.create(
        organization_code="SECOND", organization_name="第二公司", organization_type="COMPANY"
    )
    config = models.OrganizationSyncConfig.objects.get()
    config.company_roots = {**config.company_roots, "od-second": other_company.pk}
    config.save(update_fields=["company_roots"])
    first = Position.objects.create(
        position_code="P-FIRST", position_name="组织顾问", organization=company
    )
    second = Position.objects.create(
        position_code="P-SECOND", position_name="组织顾问", organization=other_company
    )
    fake = FakeFeishu()
    fake.list_job_titles = lambda: [
        {"job_title_id": "jt-shared", "name": "组织顾问", "status": True}
    ]

    services.link_existing_feishu_job_title(actor, first.pk, "jt-shared", client=fake)
    services.link_existing_feishu_job_title(actor, second.pk, "jt-shared", client=fake)

    assert models.OrganizationExternalMap.objects.filter(
        kind="POSITION", external_id="jt-shared"
    ).count() == 2


@pytest.mark.django_db
def test_title_link_can_explicitly_rebind_renamed_erp_position(actor, mapped_organization):
    company, _, _, _, _ = mapped_organization
    position = Position.objects.create(
        position_code="P-RENAME", position_name="旧职务", organization=company
    )
    fake = FakeFeishu()
    fake.list_job_titles = lambda: [
        {"job_title_id": "jt-old", "name": "旧职务", "status": True}
    ]
    services.link_existing_feishu_job_title(actor, position.pk, "jt-old", client=fake)
    position.position_name = "新职务"
    position.save(update_fields=["position_name"])
    fake.list_job_titles = lambda: [
        {"job_title_id": "jt-old", "name": "旧职务", "status": True},
        {"job_title_id": "jt-new", "name": "新职务", "status": True},
    ]

    services.link_existing_feishu_job_title(actor, position.pk, "jt-new", client=fake)

    mapping = models.OrganizationExternalMap.objects.get(kind="POSITION", internal_id=position.pk)
    assert mapping.external_id == "jt-new"
    assert mapping.last_pushed == {"name": "新职务"}


@pytest.mark.django_db
def test_retry_recovers_creation_when_feishu_response_was_lost(actor, mapped_organization):
    _, parent, _, _, _ = mapped_organization
    new_parent = Organization.objects.create(
        organization_code="HR-TRAIN", organization_name="培训中心", parent=parent
    )
    Organization.objects.create(
        organization_code="HR-TRAIN-1", organization_name="培训一组", parent=new_parent
    )
    preview = services.preview_organization_push(actor)
    services.confirm_organization_push(actor, preview["batch_id"], preview["version"])

    class LostResponseFeishu(FakeFeishu):
        lost = False

        def create_department(self, payload):
            created = super().create_department(payload)
            if not self.lost:
                self.lost = True
                raise FeishuError("feishu_unavailable")
            return created

    fake = LostResponseFeishu()
    first = services.run_organization_push(preview["batch_id"], client=fake)
    second = services.run_organization_push(preview["batch_id"], client=fake)

    assert first["status"] == "FAILED"
    assert second["status"] == "SUCCESS"
    assert len([item for item in fake.patches if item[0] == "CREATE_DEPARTMENT"]) == 2


@pytest.mark.django_db
def test_reconciliation_reports_feishu_drift_without_erp_write(actor, mapped_organization):
    _, department, _, _, _ = mapped_organization
    fake = FakeFeishu()
    fake.departments["od-hr"]["name"] = "飞书侧改名"

    result = services.reconcile_organization(client=fake)

    department.refresh_from_db()
    assert result["conflicts"] == 1
    assert department.organization_name == "人事处"


@pytest.mark.django_db
def test_reconcile_conflict_can_be_previewed_then_republished(actor, mapped_organization):
    _, department, _, _, _ = mapped_organization
    fake = FakeFeishu()
    fake.departments["od-hr"]["name"] = "飞书侧改名"
    reconciliation = services.reconcile_organization(actor=actor, client=fake)

    preview = services.preview_organization_repush(actor, reconciliation["batch_id"], client=fake)

    assert preview["status"] == "PREVIEWED"
    assert preview["items"][0]["before"]["name"] == "飞书侧改名"
    assert preview["items"][0]["after"]["name"] == "人事处"
    services.confirm_organization_push(actor, preview["batch_id"], preview["version"])
    result = services.run_organization_push(preview["batch_id"], client=fake)
    assert result["status"] == "SUCCESS"
    assert fake.departments["od-hr"]["name"] == department.organization_name


@pytest.mark.django_db
def test_repush_restores_person_primary_and_keeps_secondary(actor, mapped_organization):
    fake = FakeFeishu()
    fake.users["ou-1"]["department_ids"] = ["od-it", "od-secondary"]
    fake.users["ou-1"]["job_title"] = "飞书临时职务"
    reconciliation = services.reconcile_organization(actor=actor, client=fake)
    preview = services.preview_organization_repush(actor, reconciliation["batch_id"], client=fake)
    services.confirm_organization_push(actor, preview["batch_id"], preview["version"])

    result = services.run_organization_push(preview["batch_id"], client=fake)

    assert result["status"] == "SUCCESS"
    assert fake.users["ou-1"]["department_ids"] == ["od-hr", "od-it", "od-secondary"]
    assert fake.users["ou-1"]["job_title"] == "招聘专员"
    assert models.OrganizationSyncBatch.objects.filter(
        direction="RECONCILE", status="CONFLICT"
    ).exists()


@pytest.mark.django_db
def test_confirm_push_enqueues_one_batch_after_commit(
    actor, mapped_organization, monkeypatch, django_capture_on_commit_callbacks
):
    _, department, _, _, _ = mapped_organization
    department.organization_name = "人力资源部"
    department.save(update_fields=["organization_name"])
    preview = services.preview_organization_push(actor)
    queued = []
    monkeypatch.setattr(tasks.push_organization_batch_task, "delay", queued.append)

    with django_capture_on_commit_callbacks(execute=True):
        services.confirm_organization_push(actor, preview["batch_id"], preview["version"])

    assert queued == [preview["batch_id"]]


@pytest.mark.django_db
def test_confirm_rejects_erp_change_after_preview(actor, mapped_organization):
    _, department, _, _, _ = mapped_organization
    department.organization_name = "人力资源部"
    department.save(update_fields=["organization_name"])
    preview = services.preview_organization_push(actor)
    department.organization_name = "人才发展部"
    department.save(update_fields=["organization_name"])

    with pytest.raises(ValueError, match="stale_preview"):
        services.confirm_organization_push(actor, preview["batch_id"], preview["version"])

    assert models.OrganizationSyncBatch.objects.get(pk=preview["batch_id"]).status == "PREVIEWED"


@pytest.mark.django_db
def test_retry_recovers_user_update_when_response_was_lost(actor, mapped_organization):
    _, _, other, _, person = mapped_organization
    person.organization = other
    person.save(update_fields=["organization"])
    preview = services.preview_organization_push(actor)
    services.confirm_organization_push(actor, preview["batch_id"], preview["version"])

    class LostUserResponse(FakeFeishu):
        lost = False

        def patch_user(self, open_id, payload):
            result = super().patch_user(open_id, payload)
            if not self.lost:
                self.lost = True
                raise FeishuError("feishu_unavailable")
            return result

    fake = LostUserResponse()
    first = services.run_organization_push(preview["batch_id"], client=fake)
    second = services.run_organization_push(preview["batch_id"], client=fake)

    assert first["status"] == "FAILED"
    assert second["status"] == "SUCCESS"


@pytest.mark.django_db
def test_retry_recovers_title_only_update_after_lost_response(actor, mapped_organization):
    _, _, _, position, _ = mapped_organization
    position.position_name = "高级招聘专员"
    position.save(update_fields=["position_name"])
    preview = services.preview_organization_push(actor)
    services.confirm_organization_push(actor, preview["batch_id"], preview["version"])

    class LostTitleResponse(FakeFeishu):
        lost = False

        def patch_user(self, open_id, payload):
            result = super().patch_user(open_id, payload)
            if not self.lost:
                self.lost = True
                raise FeishuError("feishu_unavailable")
            return result

    fake = LostTitleResponse()
    fake.list_job_titles = lambda: (
        [
            {"job_title_id": "jt-1", "name": "招聘专员", "status": True},
            {"job_title_id": "jt-new", "name": "高级招聘专员", "status": True},
        ]
        if fake.lost
        else [{"job_title_id": "jt-1", "name": "招聘专员", "status": True}]
    )

    first = services.run_organization_push(preview["batch_id"], client=fake)
    second = services.run_organization_push(preview["batch_id"], client=fake)

    assert first["status"] == "FAILED"
    assert second["status"] == "SUCCESS"
    assert len(fake.patches) == 1


@pytest.mark.django_db
def test_recovery_requeues_stale_running_batch(
    actor, mapped_organization, monkeypatch, django_capture_on_commit_callbacks
):
    _, department, _, _, _ = mapped_organization
    department.organization_name = "人力资源部"
    department.save(update_fields=["organization_name"])
    preview = services.preview_organization_push(actor)
    batch_id = preview["batch_id"]
    models.OrganizationSyncBatch.objects.filter(pk=batch_id).update(
        status="RUNNING", updated_at=timezone.now() - timedelta(minutes=20)
    )
    queued = []
    monkeypatch.setattr(tasks.push_organization_batch_task, "delay", queued.append)

    with django_capture_on_commit_callbacks(execute=True):
        count = services.recover_organization_pushes(stale_seconds=600)

    assert count == 1
    assert queued == [batch_id]
    assert models.OrganizationSyncBatch.objects.get(pk=batch_id).status == "PENDING"


@pytest.mark.django_db
def test_repeated_confirm_does_not_enqueue_again(
    actor, mapped_organization, monkeypatch, django_capture_on_commit_callbacks
):
    _, department, _, _, _ = mapped_organization
    department.organization_name = "人力资源部"
    department.save(update_fields=["organization_name"])
    preview = services.preview_organization_push(actor)
    queued = []
    monkeypatch.setattr(tasks.push_organization_batch_task, "delay", queued.append)

    with django_capture_on_commit_callbacks(execute=True):
        first = services.confirm_organization_push(actor, preview["batch_id"], preview["version"])
        second = services.confirm_organization_push(actor, preview["batch_id"], preview["version"])

    assert first == second == {"batch_id": preview["batch_id"], "status": "PENDING"}
    assert queued == [preview["batch_id"]]
