import pytest
from tests.test_cli_auth import BASE, pair, post

pytest_plugins = ["tests.test_cli_auth", "tests.test_granular_project_operations"]
pytestmark = pytest.mark.django_db
ASSISTANT = "/api/v1/assistant/commands"


def test_registry_is_explicit_and_parameters_bounded(client, employee):
    _, browser = employee
    _, tokens = pair(client, browser)
    headers = {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}
    commands = client.get(ASSISTANT, **headers)
    from modules.assistant.services import command_specs

    assert commands.status_code == 200
    registered = {row["command_id"] for row in commands.json()["data"]["commands"]}
    assert registered == set(command_specs())
    assert {
        "project.list",
        "project.get",
        "quotation.context",
        "requirement.create",
        "requirement.update",
        "requirement.submit",
        "requirement.claim",
        "application.update",
        "application.submit",
        "application.withdraw",
        "quotation.create",
        "quotation.update",
        "quotation.submit",
        "acceptance.create",
        "acceptance.update",
        "acceptance.submit",
        "acceptance.withdraw",
        "project.update",
        "requirement.list",
        "requirement.get",
        "requirement.available",
        "requirement.options",
        "application.list",
        "application.get",
        "application.summary",
        "project.history",
        "project.summary",
        "trial.list",
        "trial.get",
        "trial.summary",
        "quotation.list",
        "quotation.get",
        "acceptance.list",
        "acceptance.get",
        "settlement.invoices",
        "settlement.receipts",
        "settlement.receivables",
        "settlement.summary",
        "settlement.billing-requests",
        "approval.list",
        "approval.count",
        "approval.get",
        "file.download",
        "file.upload",
        "requirement.unpublish",
        "application.direct-initiate",
        "project.reassign",
        "trial.result",
        "settlement.billing-request.complete-zero",
        "project.delivery.pause",
        "project.delivery.resume",
        "project.delivery.confirm-operating",
        "settlement.receipt.create",
        "settlement.receipt.allocate",
        "settlement.receipt.reverse",
        "settlement.allocation.reverse",
        "settlement.invoice.create",
        "settlement.group-invoice.create",
        "settlement.invoice.reverse",
        "settlement.invoice.register-receipt",
        "settlement.income.create",
        "settlement.income.allocate",
        "settlement.group.complete-zero",
        "approval.application.approve",
        "approval.application.return",
        "approval.quotation.approve",
        "approval.quotation.return",
        "approval.acceptance.approve",
        "approval.acceptance.return",
    } <= registered
    for command, params in [
        ("project.list", {"limit": 101}),
        ("project.get", {"id": 0}),
        ("quotation.context", {"project_id": 1, "submit": True}),
    ]:
        assert (
            post(client, f"{ASSISTANT}/{command}/invoke", {"params": params}, **headers).status_code
            == 422
        )
    assert (
        post(client, ASSISTANT + "/project.delete/invoke", {"params": {}}, **headers).json()[
            "error"
        ]["code"]
        == "UNKNOWN_COMMAND"
    )
    assert (
        post(
            client,
            ASSISTANT + "/project.list/invoke",
            {"params": {}, "operation_revision": "2"},
            **headers,
        ).status_code
        == 409
    )


def test_command_uses_live_domain_authorization(client, employee, mocker):
    from django.core.exceptions import PermissionDenied

    user, browser = employee
    _, tokens = pair(client, browser)
    headers = {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}
    query = mocker.patch("modules.annotation.services.project_detail", side_effect=PermissionDenied)
    response = post(client, ASSISTANT + "/project.get/invoke", {"params": {"id": 999}}, **headers)
    assert response.status_code == 403
    query.assert_called_once_with(user, 999)


def test_scope_checked_before_domain_call(client, employee, mocker):
    _, browser = employee
    device = post(
        client, BASE + "/device-requests", {"device_name": "PC", "scopes": ["project:read"]}
    ).json()["data"]
    path = f"{BASE}/device-requests/{device['id']}"
    post(browser, path + "/consent", {"approved": True, "scopes": ["project:read"]})
    tokens = post(client, path + "/token", {"device_secret": device["device_secret"]}).json()[
        "data"
    ]
    query = mocker.patch("modules.annotation.services.quotation_context")
    response = post(
        client,
        ASSISTANT + "/quotation.context/invoke",
        {"params": {"project_id": 1}},
        HTTP_AUTHORIZATION="Bearer " + tokens["access_token"],
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "SCOPE_DENIED"
    query.assert_not_called()


PROJECT_FIELDS = {
    "project_id",
    "project_code",
    "project_name",
    "project_type",
    "parent",
    "requirement_id",
    "status",
    "version",
    "commercial_workflow_version",
    "non_applicable_stages",
    "customer_name",
    "pm_name",
    "created_at",
    "updated_at",
    "can_view_finance",
    "effective_actions",
    "pending_deferred_price",
    "editable_fields",
    "requires_trial",
    "quotation_timing",
}


def test_cli_output_fields_do_not_expand_with_browser_dto():
    from modules.assistant.services import command_specs

    specs = command_specs()
    project = specs["project.get"].output_schema
    assert set(project.model_fields) == PROJECT_FIELDS
    assert specs["project.list"].output_schema.model_fields["items"].annotation == list[project]
    for name, annotation, default in (
        ("pending_deferred_price", bool, False),
        ("editable_fields", list[str], []),
        ("requires_trial", bool | None, None),
        ("quotation_timing", str, ""),
    ):
        field = project.model_fields[name]
        assert field.annotation == annotation
        assert not field.is_required()
        actual = field.get_default(call_default_factory=True)
        assert type(actual) is type(default)
        assert actual == default
    assert "events" not in specs["quotation.context"].output_schema.model_json_schema().get(
        "properties", {}
    )


def test_real_domain_visibility_and_permission_removal(client, ctx, settings):
    from django.test import Client

    from granular_helpers import grant_operation
    from modules.iam.models import FeishuIdentity

    settings.FEISHU_SSO_ENABLED = True
    settings.MMOS_CLI_INSTANCE_ID = "domain-test"
    browser = Client()
    browser.force_login(ctx.actor)
    session = browser.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=ctx.actor).pk
    session["iam_auth_version"] = ctx.actor.auth_version
    session.save()
    permission = grant_operation(ctx.person, "annotation.view_project", "self")
    ctx.project.requires_trial = True
    ctx.project.quotation_timing = "BEFORE_START"
    ctx.project.save(update_fields=["requires_trial", "quotation_timing"])
    _, tokens = pair(client, browser)
    headers = {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}
    listed = post(client, ASSISTANT + "/project.list/invoke", {"params": {}}, **headers)
    assert listed.status_code == 200, listed.content
    assert [row["project_id"] for row in listed.json()["data"]["items"]] == [ctx.project.pk]
    detail = post(
        client, ASSISTANT + "/project.get/invoke", {"params": {"id": ctx.project.pk}}, **headers
    )
    assert detail.status_code == 200, detail.content
    assert detail.json()["data"]["effective_actions"] == []
    for row in (listed.json()["data"]["items"][0], detail.json()["data"]):
        assert set(row) == PROJECT_FIELDS
        assert row["pending_deferred_price"] is False
        assert row["requires_trial"] is True
        assert row["quotation_timing"] == "BEFORE_START"
        assert row["editable_fields"] == []
    progress = grant_operation(ctx.person, "annotation.update_project_progress", "self")
    editable = post(
        client, ASSISTANT + "/project.get/invoke", {"params": {"id": ctx.project.pk}}, **headers
    )
    assert editable.status_code == 200, editable.content
    assert editable.json()["data"]["editable_fields"] == [
        "remarks",
        "management_document_url",
        "key_progress",
        "pa_ids",
        "qa_lead_ids",
        "deputy_pm_id",
        "mentor_pm_id",
    ]
    progress.delete()
    permission.delete()
    assert (
        post(
            client, ASSISTANT + "/project.get/invoke", {"params": {"id": ctx.project.pk}}, **headers
        ).status_code
        == 403
    )


def test_real_quotation_context_projection(client, ctx, settings):
    from django.test import Client

    from granular_helpers import grant_operation
    from modules.iam.models import FeishuIdentity

    settings.FEISHU_SSO_ENABLED = True
    settings.MMOS_CLI_INSTANCE_ID = "quotation-domain-test"
    browser = Client()
    browser.force_login(ctx.actor)
    session = browser.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=ctx.actor).pk
    session["iam_auth_version"] = ctx.actor.auth_version
    session.save()
    grant_operation(ctx.person, "annotation.view_project", "self")
    grant_operation(ctx.person, "annotation.view_quotation", "self")
    _, tokens = pair(client, browser)
    response = post(
        client,
        ASSISTANT + "/quotation.context/invoke",
        {"params": {"project_id": ctx.project.pk}},
        HTTP_AUTHORIZATION="Bearer " + tokens["access_token"],
    )
    assert response.status_code == 200, response.content
    assert response.json()["data"]["project_id"] == ctx.project.pk
    assert response.json()["data"]["effective_actions"] == []


@pytest.mark.parametrize(
    "command,key", [("project.get", "id"), ("quotation.context", "project_id")]
)
@pytest.mark.parametrize("missing", [True, False])
def test_not_found_commands_always_use_cli_envelope(client, ctx, settings, command, key, missing):
    from django.test import Client

    from granular_helpers import grant_operation
    from modules.iam.models import FeishuIdentity

    settings.FEISHU_SSO_ENABLED = True
    settings.MMOS_CLI_INSTANCE_ID = "not-found-test"
    browser = Client()
    browser.force_login(ctx.actor)
    session = browser.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=ctx.actor).pk
    session["iam_auth_version"] = ctx.actor.auth_version
    session.save()
    grant_operation(ctx.person, "annotation.view_project", "self")
    grant_operation(ctx.person, "annotation.view_quotation", "self")
    _, tokens = pair(client, browser)
    if missing:
        project_id = ctx.project.pk + 99999
    else:
        ctx.project.pm = ctx.other_person
        ctx.project.save(update_fields=["pm"])
        project_id = ctx.project.pk
    response = post(
        client,
        f"{ASSISTANT}/{command}/invoke",
        {"params": {key: project_id}},
        HTTP_AUTHORIZATION="Bearer " + tokens["access_token"],
    )
    assert response.status_code == 404, response.content
    assert response.json()["error"]["code"] == "NOT_FOUND"
    assert response.json()["ok"] is False
    assert response.json()["meta"]["request_id"] == response["X-Request-ID"]
    suffix = "" if command == "project.get" else "/quotation-context"
    browser_response = browser.get(f"/api/v1/annotation-projects/projects/{project_id}{suffix}")
    assert browser_response.status_code == 404
    assert browser_response.json() == {"detail": "Not Found"}
