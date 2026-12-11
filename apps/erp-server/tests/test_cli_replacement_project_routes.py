"""对照待办版本和子项目申请的可用操作验证迁移分流。"""

import pytest
from tests.test_cli_auth import post
from tests.test_cli_replacement_workflows import ROOT, data, execute_and_replay, grant
from tests.test_cli_replacement_workflows import cli_instance as cli_instance
from tests.test_cli_sensitive_approvals import business_task as business_task
from tests.test_pmo_project_initiation import case as case

from modules.annotation.models import AcceptanceBatch, Project, ProjectInitiationRequest
from modules.assistant.models import CommandPlan
from modules.assistant.services import command_specs

pytestmark = pytest.mark.django_db


def read(client, headers, command, **params):
    return data(post(client, f"{ROOT}/commands/{command}/invoke", {"params": params}, **headers))


@pytest.mark.parametrize("business_task", ["acceptance", "acceptance_subproject"], indirect=True)
def test_review_one_acceptance_with_its_business_version(client, business_task):
    _, _, browser, _, project, task, _ = business_task
    approve = "approval.acceptance.approve"
    headers = grant(client, browser, "approval.pending-inbox", "approval.get", approve)
    inbox = read(client, headers, "approval.pending-inbox")
    todo = next(
        row["approval"]
        for row in inbox["items"]
        if (row.get("approval") or {}).get("id") == task.pk
    )
    detail = read(client, headers, "approval.get", id=todo["id"])
    version = detail["acceptance"]["version"]
    assert todo["can_review"] and version != todo["assignment_version"]
    params = {"version": version, "reason": "验收通过"}
    if project.project_type == "ORDINARY":
        result = execute_and_replay(
            client, browser, headers, approve, {"task_id": task.pk, **params}, result_id="task_id"
        )
        assert result["task_id"] == task.pk
    else:
        denied = post(
            client,
            f"{ROOT}/plans",
            {
                "command_id": approve,
                "operation_revision": command_specs()[approve].operation_revision,
                "params": {"task_id": task.pk, **params},
            },
            **headers,
        )
        assert denied.status_code == 409 and not CommandPlan.objects.exists()
        reviewed = post(
            browser, f"/api/v1/approvals/todos/{task.pk}/review", {"decision": "APPROVE", **params}
        )
        assert reviewed.status_code == 200, reviewed.content
    assert AcceptanceBatch.objects.get(pk=task.instance.object_id).status == "ACCEPTED"


@pytest.mark.parametrize("method", ["direct", "submit"])
def test_child_initiation_preserves_parent_in_both_modes(client, case, settings, method):
    settings.PROJECT_FLOW_REVISION = 7
    save, submit, direct = (
        "subproject.application.save",
        "subproject.application.submit",
        "subproject.application.direct-initiate",
    )
    browser = case.pmo.client if method == "direct" else case.other.client
    command = direct if method == "direct" else submit
    headers = grant(client, browser, "subproject.inheritance", save, command)
    inheritance = read(client, headers, "subproject.inheritance", parent_id=case.parent.pk)
    draft = {key: inheritance[key] for key in ("parent_id", "parent_version", "inheritance_token")}
    draft["project_name"] = "保留父项目的申请"
    if method == "direct":
        draft.update(initiation_entry="PMO", pm_id=case.pm.person.pk)
    app = execute_and_replay(client, browser, headers, save, draft)
    assert app["can_direct_initiate"] is (method == "direct")
    assert app["can_submit"] is (method == "submit")
    result = execute_and_replay(
        client, browser, headers, command, {"application_id": app["id"], "version": app["version"]}
    )
    if method == "submit":
        assert result["status"] == "SUBMITTED" and result["project_id"] is None
        approve = "approval.subproject.approve"
        reviewer = case.pmo.client
        review_headers = grant(client, reviewer, "approval.get", approve)
        task_id = result["todo_id"]
        detail = read(client, review_headers, "approval.get", id=task_id)
        assert detail["type"] == "PROJECT_SUBPROJECT" and detail["can_review"]
        assert detail["application"]["id"] == app["id"] and detail["submitted_snapshot"] is None
        own_headers = grant(client, browser, "approval.get")
        own = read(client, own_headers, "approval.get", id=task_id)
        assert not own["can_review"] and own["application"] is None
        execute_and_replay(
            client,
            reviewer,
            review_headers,
            approve,
            {"task_id": task_id, "version": detail["application"]["version"]},
            result_id="task_id",
        )
    record = ProjectInitiationRequest.objects.get(pk=app["id"])
    assert record.status == "APPROVED"
    assert Project.objects.get(pk=record.project_id).parent_id == case.parent.pk
    assert Project.objects.filter(parent=case.parent).count() == 1
