"""子项目草稿按实际入口办理，原键重放沿用首次保存结果。"""

import pytest
from tests.test_cli_plans import confirm
from tests.test_cli_replacement_project_routes import read
from tests.test_cli_replacement_workflows import cli_instance as cli_instance
from tests.test_cli_replacement_workflows import data, execute_and_replay, grant, request_plan
from tests.test_pmo_project_initiation import case as case
from tests.test_pmo_project_initiation import post

from modules.annotation import services
from modules.annotation.models import ProjectInitiationRequest
from modules.assistant.models import CommandExecution, CommandPlan
from modules.iam.models import PermissionScope

pytestmark = [pytest.mark.django_db, pytest.mark.parametrize("case", ["GRANULAR"], indirect=True)]
SAVE = "subproject.application.save"
INHERIT = "subproject.inheritance"
SUBMIT = "subproject.application.submit"


def parent_fields(client, headers, parent):
    info = read(client, headers, INHERIT, parent_id=parent.pk)
    return {key: info[key] for key in ("parent_id", "parent_version", "inheritance_token")}


def test_pmo_can_save_with_the_parent_offered_for_subprojects(client, case, settings):
    settings.PROJECT_FLOW_REVISION = 7
    pmo = case.pmo
    PermissionScope.objects.filter(person=pmo.person, permission__codename="view_project").update(
        scope="self"
    )
    assert case.parent.pm_id != pmo.person.pk
    options = services.subproject_parent_options(pmo.user, {})
    assert case.parent.pk in {item["id"] for item in options["items"]}
    headers = grant(client, pmo.client, INHERIT, SAVE)
    base = parent_fields(client, headers, case.parent)
    params = {**base, "project_name": "专用父项目", "pm_id": pmo.person.pk}
    erp = post(pmo.client, "subprojects/applications", {**params, "idempotency_key": "erp-draft"})
    assert erp.status_code == 200, erp.content
    result = execute_and_replay(client, pmo.client, headers, SAVE, params)
    assert result["id"] != erp.json()["id"]
    for draft in (erp.json(), result):
        assert draft["parent_id"] == case.parent.pk and draft["initiation_entry"] == "PMO"
        assert draft["responsible_pm_id"] == pmo.person.pk
    pm_headers = grant(client, case.pm.client, SAVE)
    denied = request_plan(client, pm_headers, SAVE, {**base, "project_name": "范围外主项目"})
    assert denied.status_code == 403
    assert ProjectInitiationRequest.objects.filter(parent=case.parent).count() == 2
    assert CommandExecution.objects.filter(command_id=SAVE).count() == 1


def test_saved_pm_entry_keeps_parent_scope_after_promotion(client, case, settings):
    settings.PROJECT_FLOW_REVISION = 7
    pmo = case.pmo
    assignment = PermissionScope.objects.get(
        person=pmo.person, permission__codename="assign_application_pm"
    )
    assignment.scope = "self"
    assignment.save(update_fields=["scope"])
    case.parent.pm = pmo.person
    case.parent.save(update_fields=["pm"])
    headers = grant(client, pmo.client, INHERIT, SAVE)
    params = {**parent_fields(client, headers, case.parent), "project_name": "PM 入口草稿"}
    draft = execute_and_replay(client, pmo.client, headers, SAVE, params)
    assert draft["initiation_entry"] == "PM"
    edit = {**params, "application_id": draft["id"], "version": draft["version"]}
    pending = data(request_plan(client, headers, SAVE, edit))
    assignment.scope = "all"
    assignment.save(update_fields=["scope"])
    case.parent.pm = case.other.person
    case.parent.save(update_fields=["pm"])
    edit = {
        **parent_fields(client, headers, case.parent),
        "application_id": draft["id"],
        "version": draft["version"],
    }
    refused = request_plan(client, headers, SAVE, edit)
    assert refused.status_code == 403
    assert client.get(f"/api/v1/assistant/plans/{pending['id']}", **headers).status_code == 403
    assert confirm(pmo.client, pending).status_code == 403
    assert ProjectInitiationRequest.objects.get(pk=draft["id"]).version == draft["version"]


def test_detail_draft_keeps_its_origin_and_rejects_edits_after_submission(client, case, settings):
    settings.PROJECT_FLOW_REVISION = 7
    browser = case.other.client
    headers = grant(client, browser, INHERIT, SAVE, SUBMIT, confirm_high_risk=False)
    base = parent_fields(client, headers, case.parent)
    origin = {"entry_source": "PROJECT_DETAIL", "entry_parent_id": case.parent.pk}
    created = execute_and_replay(
        client, browser, headers, SAVE, {**base, **origin, "project_name": "详情页草稿"}
    )
    edit = {
        **base,
        "application_id": created["id"],
        "version": created["version"],
        "project_name": "修订名称",
    }
    for conflict in ({"entry_source": "CREATE"}, {"entry_parent_id": None}):
        response = request_plan(client, headers, SAVE, {**edit, **conflict})
        assert response.status_code == 409
    revised = execute_and_replay(client, browser, headers, SAVE, edit, key="rename-draft")
    assert revised["id"] == created["id"] and revised["version"] == created["version"] + 1
    assert revised["snapshot"]["project_name"] == "修订名称"
    row = ProjectInitiationRequest.objects.get(pk=created["id"])
    assert {field: row.details[field] for field in origin} == origin
    edit["version"] = revised["version"]
    pending_edit = data(request_plan(client, headers, SAVE, edit))
    submitted = execute_and_replay(
        client, browser, headers, SUBMIT, {"application_id": row.pk, "version": revised["version"]}
    )
    stale = confirm(browser, pending_edit)
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "PLAN_STALE"
    assert CommandPlan.objects.get(pk=pending_edit["id"]).confirmed_at is None
    assert (
        request_plan(client, headers, SAVE, {**edit, "version": submitted["version"]}).status_code
        == 409
    )
    row.refresh_from_db()
    assert row.status == "SUBMITTED" and row.version == submitted["version"]
    assert CommandExecution.objects.filter(command_id=SAVE).count() == 2
