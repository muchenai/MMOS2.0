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
    assert commands.status_code == 200
    assert {row["command_id"] for row in commands.json()["data"]["commands"]} == {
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
        "project.void",
        "trial.result",
        "acceptance.confirm",
        "acceptance.customer-return",
        "acceptance.void",
        "settlement.billing-request.complete-zero",
        "project.delivery.establish",
        "project.delivery.start",
        "project.delivery.final-review",
        "project.delivery.reopen",
        "project.delivery.settle",
        "project.delivery.close",
        "project.delivery.update-plan",
        "project.delivery.pause",
        "project.delivery.resume",
        "project.delivery.confirm-operating",
        "project.delivery.stage-deliver",
        "project.delivery.final-deliver",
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
    }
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


def test_cli_output_fields_do_not_expand_with_browser_dto():
    from modules.assistant.services import command_specs

    project = command_specs()["project.get"].output_schema
    assert set(project.model_fields) == {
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
    }
    assert "events" not in command_specs()[
        "quotation.context"
    ].output_schema.model_json_schema().get("properties", {})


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
