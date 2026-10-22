from uuid import uuid4

import pytest
from django.test import Client
from tests.granular_helpers import create_ready_actor, grant_operation

from modules.annotation import services
from modules.annotation.models import (
    Project,
    ProjectInitiationRequest,
    ProjectRequirement,
    SubprojectCommand,
)
from modules.approval.models import ApprovalInstance, ApprovalTask
from modules.iam.models import FeishuIdentity

from . import test_subproject_reviews as foundation_tests

review_fixture = foundation_tests.review_fixture
subproject_fixture = foundation_tests.subproject_fixture

pytestmark = pytest.mark.django_db


@pytest.fixture
def ordinary_actor(review_fixture, settings):
    actor, person = create_ready_actor(settings, suffix="ordinary-submit-name")
    for code in ("view_project", "view_application", "edit_application", "submit_application"):
        grant_operation(person, "annotation." + code, "self")
    return actor, person


def client_for(user):
    client = Client()
    client.force_login(user)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=user).pk
    session["iam_auth_version"] = user.auth_version
    session.save()
    return client


@pytest.mark.parametrize("draft_status", ["EDITING", "RETURNED"])
@pytest.mark.parametrize(
    "existing_status,name",
    [("OPERATING", "项目 Alpha"), ("ENDED", " 项目 ALPHA "), ("VOIDED", "\t项目 alpha\u3000")],
)
def test_ordinary_submit_rejects_existing_name_before_opening_approval(
    review_fixture, ordinary_actor, draft_status, existing_status, name
):
    f = review_fixture
    actor, person = ordinary_actor
    Project.objects.create(
        project_code="TAKEN", project_name="项目 Alpha", customer=f.customer, status=existing_status
    )
    draft = ProjectInitiationRequest.objects.create(
        status=draft_status,
        requirement=ProjectRequirement.objects.create(name="普通项目需求", customer=f.customer),
        actor=actor,
        responsible_pm=person,
        snapshot={
            "project_name": name,
            "customer_id": f.customer.pk,
            "task_type": "标注",
            "start_date": "2026-10-01",
        },
    )
    before = ProjectInitiationRequest.objects.filter(pk=draft.pk).values().get()
    tasks, instances = ApprovalTask.objects.count(), ApprovalInstance.objects.count()
    response = client_for(actor).post(
        f"/api/v1/annotation-projects/applications/{draft.pk}/submit",
        {"version": draft.version},
        content_type="application/json",
    )
    assert response.status_code == 409, response.content
    assert response.json()["detail"] == "项目名称已存在，请使用其他名称"
    assert ProjectInitiationRequest.objects.filter(pk=draft.pk).values().get() == before
    assert ApprovalTask.objects.count() == tasks
    assert ApprovalInstance.objects.count() == instances


@pytest.mark.parametrize("name", ["子项目 Alpha", " 子项目 ALPHA ", "\t子项目 alpha\u3000"])
def test_child_submit_rejects_existing_name_without_consuming_command(review_fixture, name):
    f = review_fixture
    Project.objects.create(project_code="TAKEN", project_name="子项目 Alpha", customer=f.customer)
    draft = f.save(
        project_name=name, quotation={"pricing_method": "计件", "unit_price": "2.125000"}
    )
    before = ProjectInitiationRequest.objects.filter(pk=draft["id"]).values().get()
    key = str(uuid4())
    tasks, instances = ApprovalTask.objects.count(), ApprovalInstance.objects.count()
    response = client_for(f.creator).post(
        f"/api/v1/annotation-projects/subprojects/applications/{draft['id']}/submit",
        {"version": draft["version"], "idempotency_key": key},
        content_type="application/json",
    )
    assert response.status_code == 409, response.content
    assert response.json()["detail"] == "项目名称已存在，请使用其他名称"
    assert ProjectInitiationRequest.objects.filter(pk=draft["id"]).values().get() == before
    assert not SubprojectCommand.objects.filter(actor=f.creator, key=key).exists()
    assert ApprovalTask.objects.count() == tasks
    assert ApprovalInstance.objects.count() == instances


def test_ordinary_unique_name_can_be_submitted(review_fixture, ordinary_actor):
    f = review_fixture
    actor, person = ordinary_actor
    draft = ProjectInitiationRequest.objects.create(
        status="EDITING",
        requirement=ProjectRequirement.objects.create(name="普通项目需求", customer=f.customer),
        actor=actor,
        responsible_pm=person,
        snapshot={
            "project_name": "新的普通项目",
            "customer_id": f.customer.pk,
            "task_type": "标注",
            "start_date": "2026-10-01",
        },
    )
    result = services.submit_application(actor, draft.pk, {"version": draft.version})
    assert result["status"] == "SUBMITTED"
    assert ApprovalTask.objects.get().status == "PENDING"
