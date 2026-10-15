import pytest
from django.db import IntegrityError, transaction
from ninja.errors import HttpError

from modules.annotation.models import Customer, Project
from test_project_v1 import admin, setup_project, sso  # noqa: F401, F811

pytestmark = pytest.mark.django_db


@pytest.fixture
def existing():
    customer = Customer.objects.create(customer_code="NAME", customer_name="客户")
    return Project.objects.create(
        project_code="NAME001", project_name="项目 Alpha", customer=customer
    )


@pytest.mark.parametrize("name", ["项目 Alpha", " 项目 Alpha ", "项目 ALPHA", "\t项目 Alpha\u3000"])
def test_database_rejects_duplicate_names(existing, name):
    with pytest.raises(IntegrityError), transaction.atomic():
        Project.objects.create(
            project_code="NAME002", project_name=name, customer=existing.customer
        )


def test_name_validation_excludes_current_project_and_is_global(existing):
    from modules.annotation.use_cases.project_names import validate_project_name

    assert validate_project_name(" 项目 Alpha ", exclude_id=existing.pk) == "项目 Alpha"
    existing.status = "CLOSED"
    existing.save()
    with pytest.raises(HttpError, match="项目名称已存在"):
        validate_project_name("项目 ALPHA")


def test_racing_insert_returns_business_conflict(existing):
    from modules.annotation.use_cases.project_names import project_name_write

    with pytest.raises(HttpError, match="项目名称已存在"), project_name_write():
        Project.objects.create(
            project_code="NAME002", project_name="项目 ALPHA", customer=existing.customer
        )
    assert Project.objects.count() == 1


def test_create_and_rename_api_conflicts_and_idempotent_retry(request):
    admin_client = request.getfixturevalue("admin")
    project_setup = request.getfixturevalue("setup_project")
    from test_project_v1 import BASE, patch, post

    _, _, _, payload = project_setup
    first = post(admin_client, BASE + "projects", payload)
    assert first.status_code == 200
    row = first.json()
    assert post(admin_client, BASE + "projects", payload).json()["project_id"] == row["project_id"]
    duplicate = post(admin_client, BASE + "projects", {**payload, "idempotency_key": "duplicate"})
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"] == "项目名称已存在，请使用其他名称"
    second = post(
        admin_client,
        BASE + "projects",
        {
            **payload,
            "idempotency_key": "different",
            "project_name": "不同项目",
        },
    ).json()
    url = BASE + f"projects/{second['project_id']}"
    response = patch(
        admin_client, url, {"version": second["version"], "project_name": payload["project_name"]}
    )
    assert response.status_code == 409
    unchanged = patch(admin_client, url, {"version": second["version"], "project_name": "不同项目"})
    assert unchanged.status_code == 200


@pytest.mark.django_db(transaction=True)
def test_migration_preserves_oldest_name_and_suffixes_later_projects():
    from importlib import import_module

    from django.apps import apps
    from django.db import connection

    constraint = next(
        c for c in Project._meta.constraints if c.name == "project_name_normalized_uq"
    )
    with connection.schema_editor() as editor:
        editor.remove_constraint(Project, constraint)
    try:
        customer = Customer.objects.create(customer_code="MIG", customer_name="迁移客户")
        first = Project.objects.create(
            project_code="MIG001", project_name="项目 Alpha", customer=customer
        )
        later = Project.objects.create(
            project_code="MIG002", project_name=" 项目 ALPHA ", customer=customer
        )
        migration = import_module("modules.annotation.migrations.0050_project_name_unique")
        with connection.schema_editor() as editor:
            migration.resolve_duplicate_names(apps, editor)
        first.refresh_from_db()
        later.refresh_from_db()
        assert first.project_name == "项目 Alpha"
        assert later.project_name == "项目 ALPHA（MIG002）"
        assert later.version == 2
    finally:
        with connection.schema_editor() as editor:
            editor.add_constraint(Project, constraint)


def test_approval_conflict_does_not_consume_application(settings):
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    from modules.annotation.models import ProjectInitiationRequest
    from test_project_review import _submitted_application

    reviewer, _, application_id, submitted = _submitted_application()
    application = ProjectInitiationRequest.objects.get(pk=application_id)
    Project.objects.create(
        project_code="TAKEN",
        project_name=application.snapshot["project_name"],
        customer_id=application.snapshot["customer_id"],
    )
    response = reviewer.post(
        f"/api/v1/annotation-projects/applications/{application_id}/review",
        {"version": submitted["version"], "decision": "APPROVE"},
        content_type="application/json",
    )
    assert response.status_code == 409
    application.refresh_from_db()
    assert application.status == "SUBMITTED"
    assert application.project_id is None


@pytest.mark.django_db(transaction=True)
def test_two_concurrent_creates_only_allow_one_name():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import connection

    from modules.annotation.use_cases.project_names import project_name_write

    customer = Customer.objects.create(customer_code="RACE", customer_name="并发客户")
    barrier = Barrier(2)

    def insert(code):
        try:
            barrier.wait(timeout=10)
            with project_name_write():
                Project.objects.create(
                    project_code=code,
                    project_name="同名并发项目",
                    customer_id=customer.pk,
                )
            return 201
        except HttpError as exc:
            return exc.status_code
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(insert, ["RACE001", "RACE002"]))
    assert sorted(results) == [201, 409]
    assert Project.objects.filter(project_name="同名并发项目").count() == 1
