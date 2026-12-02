from datetime import timedelta

import pytest
from django.test import Client
from django.utils import timezone

from granular_helpers import grant_operation
from modules.annotation import services as annotation
from modules.annotation.models import PersonnelArrangement, Project, ProjectInitiationRequest
from modules.approval import services
from modules.approval.models import ApprovalTask
from modules.iam.models import FeishuIdentity
from test_project_approval_routing import publish
from test_project_approval_routing import routing_case as routing_case

URL = "/api/v1/approvals/pending-inbox"
pytestmark = pytest.mark.django_db


def session(actor):
    client = Client()
    client.force_login(actor)
    current = client.session
    current["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    current["iam_auth_version"] = actor.auth_version
    current.save()
    return client


def pending_task(case, application):
    return services.open_project_task(
        application_id=application.pk,
        initiator_id=case.initiator.pk,
        round=1,
        snapshot=application.snapshot,
    )


def test_pending_inbox_merges_time_and_stable_keys_before_paging(routing_case, monkeypatch, mocker):
    from modules.approval.use_cases import todos

    c = routing_case
    publish(c)
    first = pending_task(c, c.application)
    second = pending_task(
        c,
        ProjectInitiationRequest.objects.create(
            parent=c.application.parent,
            parent_version=1,
            actor=c.initiator,
            responsible_pm=c.owner,
            project_type="SUBPROJECT",
            status="SUBMITTED",
            idempotency_key="inbox-second",
            snapshot={"project_name": "第二项"},
        ),
    )
    stamp = timezone.now()
    ApprovalTask.objects.filter(pk__in=[first.pk, second.pk]).update(created_at=stamp)
    confirm = f"PERSONNEL_CONFIRM:{first.pk}"
    backfill = f"PERSONNEL_BACKFILL:{first.pk}"
    returned = f"PERSONNEL_RETURN:{first.pk}"

    def scheduling(actor):
        assert actor.pk == c.reviewer.pk
        return [
            dict(
                key=key,
                kind=key.split(":")[0],
                title="调配",
                project_id=1,
                project_name="项目",
                person_name="人员",
                target_url="/project-people",
                created_at=created,
            )
            for key, created in [
                (returned, None),
                (confirm, stamp),
                (backfill, stamp + timedelta(days=1)),
            ]
        ]

    monkeypatch.setattr(annotation, "scheduling_pending_inbox_items", scheduling)
    projections = mocker.spy(todos, "_todo_result")
    client = session(c.reviewer)
    expected = [backfill, f"APPROVAL:{second.pk}", f"APPROVAL:{first.pk}", confirm, returned]
    actual = []
    for offset in (0, 2, 4):
        response = client.get(URL, {"limit": 2, "offset": offset})
        assert response.status_code == 200
        page = response.json()
        assert page["count"] == len(expected)
        actual.extend(page["items"])
        assert projections.call_count == sum(item["kind"] == "APPROVAL" for item in actual)
    assert [row["key"] for row in actual] == expected
    assert [row["approval"] for row in actual if row["kind"] == "APPROVAL"] == client.get(
        "/api/v1/approvals/todos", {"tab": "PENDING"}
    ).json()["items"]
    assert actual[2]["target_url"] == f"/todos/{first.pk}"
    assert all(actual[i]["approval"] is None for i in (0, 3, 4))
    assert actual[-1]["created_at"] is None
    assert client.get(URL, {"offset": 99}).json() == {"count": 5, "items": []}


def test_real_approval_and_overdue_return_refresh_independently_on_permission_change(routing_case):
    c = routing_case
    publish(c)
    task = pending_task(c, c.application)
    project = Project.objects.create(
        project_name="借入项目",
        project_code="INBOX",
        pm=c.person,
        customer=c.application.parent.customer,
        status="OPERATING",
    )
    loan = PersonnelArrangement.objects.create(
        kind="SECONDMENT",
        status="ACTIVE",
        person=c.owner,
        project=project,
        manager=c.person,
        actor=c.reviewer,
        starts_on=timezone.localdate() - timedelta(days=3),
        ends_on=timezone.localdate() - timedelta(days=2),
    )
    reviewer = session(c.reviewer)
    response = reviewer.get(URL)
    assert response.status_code == 200
    assert [row["key"] for row in response.json()["items"]] == [f"APPROVAL:{task.pk}"]
    grant_operation(c.person, "annotation.read_personnel_schedule", "self")
    action = grant_operation(c.person, "annotation.return_personnel_schedule", "self")
    data = reviewer.get(URL).json()
    assert data["count"] == 2
    approval, returned = data["items"]
    assert approval["key"] == f"APPROVAL:{task.pk}"
    assert returned["key"] == f"PERSONNEL_RETURN:{loan.pk}"
    assert returned["approval"] is None
    assert returned["project_name"] == project.project_name
    assert returned["person_name"] == c.owner.name
    assert f"arrangement_id={loan.pk}" in returned["target_url"]
    action.delete()
    assert reviewer.get(URL).json() == response.json()
    assert not any(t["id"] == task.pk for t in services.todos(c.initiator)["items"])
    assert session(c.initiator).get(URL).json() == {"count": 0, "items": []}
    assert Client().get(URL).status_code == 401
