import pytest

from modules.audit.models import BusinessOperation
from modules.hr.models import EmploymentAssignment, Person
from modules.iam.models import LoginGrant, User
from modules.integration import services
from modules.integration.feishu.organization_client import DirectorySnapshot
from modules.integration.models import OrganizationExternalMap, OrganizationSyncBatch
from modules.organization.models import Organization, Position


@pytest.fixture
def admin(db, settings):
    settings.FEISHU_CLIENT_ID = "org-import-app"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["org-import-tenant"]
    return User.objects.create_user(username="org-import-admin", is_superuser=True)


@pytest.fixture
def company(db):
    return Organization.objects.create(
        organization_code="COMPANY", organization_name="总公司", organization_type="COMPANY"
    )


@pytest.fixture
def snapshot():
    return DirectorySnapshot(
        departments=(
            {
                "open_department_id": "od-1",
                "department_id": "D1",
                "parent_department_id": "0",
                "name": "人事处",
            },
            {
                "open_department_id": "od-2",
                "department_id": "D2",
                "parent_department_id": "od-1",
                "name": "招聘组",
            },
        ),
        job_titles=({"job_title_id": "jt-1", "name": "招聘专员", "status": True},),
        users=(
            {
                "open_id": "ou-1",
                "employee_no": "E-1",
                "name": "张三",
                "department_ids": ["od-2"],
                "orders": [],
                "job_title": "招聘专员",
                "status": "ACTIVE",
            },
        ),
        scope={"department_ids": ["D1"], "user_ids": []},
        snapshot_hash="a" * 64,
    )


@pytest.mark.django_db
def test_import_preview_does_not_change_organization(admin, company, snapshot):
    preview = services.preview_organization_import(admin, {"od-1": company.pk}, snapshot=snapshot)

    assert preview["counts"] == {"departments_new": 2, "positions_new": 1, "people_new": 1}
    assert preview["conflicts"] == []
    assert len(preview["items"]) == 4
    assert {item["kind"] for item in preview["items"]} == {"DEPARTMENT", "POSITION", "PERSON"}
    person_change = next(item for item in preview["items"] if item["kind"] == "PERSON")
    assert person_change["before"] == {}
    assert person_change["after"]["employee_no"] == "E-1"
    assert Organization.objects.count() == 1
    assert not Position.objects.exists()
    assert not Person.objects.exists()
    assert OrganizationSyncBatch.objects.get(pk=preview["batch_id"]).status == "PREVIEWED"


@pytest.mark.django_db
def test_existing_person_preview_preserves_erp_name(admin, company, snapshot):
    Person.objects.create(employee_no="E-1", name="ERP 姓名", status="ACTIVE")

    preview = services.preview_organization_import(admin, {"od-1": company.pk}, snapshot=snapshot)

    person_change = next(item for item in preview["items"] if item["kind"] == "PERSON")
    assert person_change["before"]["name"] == "ERP 姓名"
    assert person_change["after"]["name"] == "ERP 姓名"


@pytest.mark.django_db
def test_import_execute_is_idempotent_and_preserves_assignment(
    admin, company, snapshot, monkeypatch
):
    monkeypatch.setattr(
        "modules.integration.use_cases.organization_import.FeishuOrganizationClient.fetch_snapshot",
        lambda self: snapshot,
    )
    preview = services.preview_organization_import(admin, {"od-1": company.pk}, snapshot=snapshot)

    first = services.execute_organization_import(admin, preview["batch_id"], preview["version"])
    second = services.execute_organization_import(admin, preview["batch_id"], preview["version"])

    person = Person.objects.get(employee_no="E-1")
    assert first == second
    assert Organization.objects.count() == 3
    assert Position.objects.count() == 1
    assert person.organization.organization_name == "招聘组"
    assert person.position.position_name == "招聘专员"
    assert EmploymentAssignment.objects.filter(person=person, is_primary=True).count() == 1
    assert OrganizationExternalMap.objects.filter(kind="DEPARTMENT").count() == 2
    assert OrganizationExternalMap.objects.filter(kind="POSITION").count() == 1
    assert not LoginGrant.objects.exists()
    assert BusinessOperation.objects.filter(
        actor=admin,
        action="organization.imported",
        object_type="organization_sync_batch",
        object_id=preview["batch_id"],
    ).exists()


@pytest.mark.django_db
def test_stale_import_preview_does_not_write(admin, company, snapshot):
    preview = services.preview_organization_import(admin, {"od-1": company.pk}, snapshot=snapshot)

    with pytest.raises(ValueError, match="stale_preview"):
        services.execute_organization_import(admin, preview["batch_id"], "wrong-version")

    assert Organization.objects.count() == 1


@pytest.mark.django_db
def test_missing_employee_number_is_visible_and_skipped(admin, company, snapshot, monkeypatch):
    user = {**snapshot.users[0], "employee_no": ""}
    snapshot = DirectorySnapshot(
        departments=snapshot.departments,
        job_titles=snapshot.job_titles,
        users=(user,),
        scope=snapshot.scope,
        snapshot_hash="b" * 64,
    )
    monkeypatch.setattr(
        "modules.integration.use_cases.organization_import.FeishuOrganizationClient.fetch_snapshot",
        lambda self: snapshot,
    )
    preview = services.preview_organization_import(admin, {"od-1": company.pk}, snapshot=snapshot)

    assert preview["conflicts"][0]["code"] == "missing_employee_no"
    services.execute_organization_import(admin, preview["batch_id"], preview["version"])
    assert not Person.objects.exists()
    assert not EmploymentAssignment.objects.exists()


@pytest.mark.django_db
def test_duplicate_feishu_title_name_blocks_import(admin, company, snapshot):
    snapshot = DirectorySnapshot(
        departments=snapshot.departments,
        job_titles=(
            *snapshot.job_titles,
            {"job_title_id": "jt-2", "name": "招聘专员", "status": True},
        ),
        users=snapshot.users,
        scope=snapshot.scope,
        snapshot_hash="c" * 64,
    )

    preview = services.preview_organization_import(admin, {"od-1": company.pk}, snapshot=snapshot)

    assert preview["status"] == "BLOCKED"
    assert any(item["code"] == "duplicate_job_title_name" for item in preview["conflicts"])


@pytest.mark.django_db
def test_feishu_change_after_preview_rejects_import(admin, company, snapshot, monkeypatch):
    preview = services.preview_organization_import(admin, {"od-1": company.pk}, snapshot=snapshot)
    changed = DirectorySnapshot(
        departments=snapshot.departments,
        job_titles=snapshot.job_titles,
        users=snapshot.users,
        scope=snapshot.scope,
        snapshot_hash="changed".ljust(64, "0"),
    )
    monkeypatch.setattr(
        "modules.integration.use_cases.organization_import.FeishuOrganizationClient.fetch_snapshot",
        lambda self: changed,
    )

    with pytest.raises(ValueError, match="stale_snapshot"):
        services.execute_organization_import(admin, preview["batch_id"], preview["version"])

    assert Organization.objects.count() == 1


@pytest.mark.django_db
def test_existing_different_position_is_skipped_in_preview(admin, company, snapshot):
    root = Organization.objects.create(
        organization_code="HR", organization_name="人事处", parent=company
    )
    department = Organization.objects.create(
        organization_code="RECRUIT", organization_name="招聘组", parent=root
    )
    for external_id, internal_id in (("od-1", root.pk), ("od-2", department.pk)):
        OrganizationExternalMap.objects.create(
            app_id="org-import-app",
            tenant_key="org-import-tenant",
            kind="DEPARTMENT",
            external_id=external_id,
            internal_id=internal_id,
        )
    old_position = Position.objects.create(
        position_code="OLD-P", position_name="旧职位", organization=company
    )
    Person.objects.create(
        employee_no="E-1", name="张三", organization=department, position=old_position
    )

    preview = services.preview_organization_import(admin, {"od-1": company.pk}, snapshot=snapshot)

    assert any(item["code"] == "assignment_conflict" for item in preview["conflicts"])
    assert preview["counts"]["people_new"] == 0
