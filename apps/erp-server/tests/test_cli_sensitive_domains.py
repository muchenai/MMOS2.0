import pytest
from pydantic import ValidationError

from modules.annotation.cli_sensitive import operations
from modules.iam.use_cases.cli_credentials import SCOPES

COMMANDS = {
    "application.direct-initiate",
    "project.reassign",
    "project.void",
    "trial.result",
    "acceptance.confirm",
    "acceptance.customer-return",
    "acceptance.void",
    "settlement.billing-request.complete-zero",
    *(
        "project.delivery." + action
        for action in (
            "establish",
            "start",
            "final-review",
            "reopen",
            "settle",
            "close",
            "update-plan",
            "pause",
            "resume",
            "confirm-operating",
            "stage-deliver",
            "final-deliver",
        )
    ),
}


@pytest.mark.parametrize("command", sorted(COMMANDS))
def test_fixed_sensitive_contract(command):
    specs = {spec.command_id: spec for spec in operations()}
    assert command in specs
    spec = specs[command]
    assert spec.scope == command.replace(".", ":")
    assert spec.scope in SCOPES
    assert spec.confirmation_mode == "session"
    assert spec.idempotency_mode == "required"
    assert "action" not in spec.input_schema.model_fields
    assert "accepted" not in spec.input_schema.model_fields
    assert "idempotency_key" not in spec.input_schema.model_fields
    valid_values = {
        "id": 1,
        "trial_id": 1,
        "version": 1,
        "pm_id": 2,
        "result": "SUCCESS",
        "reason": "业务确认",
    }
    payload = {
        name: value
        for name, value in valid_values.items()
        if name in spec.input_schema.model_fields
    }
    spec.input_schema.model_validate(payload)
    for field, value in {
        "action": "CLOSE",
        "accepted": True,
        "type": "legacy",
        "key": "business-key",
        "idempotency_key": "business-key",
    }.items():
        with pytest.raises(ValidationError) as caught:
            spec.input_schema.model_validate({**payload, field: value})
        assert [(error["loc"], error["type"]) for error in caught.value.errors()] == [
            ((field,), "extra_forbidden")
        ]


def test_delivery_disabled_operations():
    specs = {spec.command_id: spec for spec in operations()}
    for action in ("stage-deliver", "final-deliver"):
        spec = specs["project.delivery." + action]
        assert spec.availability == "not_enabled"
        assert spec.reason_code
        assert spec.reason
        from erp_server.cli import CliError
        from modules.annotation.cli_sensitive import execute

        with pytest.raises(CliError) as error:
            execute(None, spec.command_id, {}, key="disabled", prepared=None)
        assert error.value.code == "COMMAND_NOT_ENABLED"


@pytest.fixture
def domain(settings):
    from django.contrib.auth import get_user_model
    from tests.test_project_trials import _approved_trial

    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False
    pmo, pm, project, trial = _approved_trial(commercial_workflow_version=2)
    actor = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    return actor, pmo, pm, project, trial


@pytest.mark.django_db
@pytest.mark.parametrize("result", ["SUCCESS", "FAILURE"])
def test_trial_preview_and_execute(domain, result, django_capture_on_commit_callbacks):
    from modules.annotation import services

    actor, _, _, project, trial = domain
    params = {
        "trial_id": trial.pk,
        "version": trial.version,
        "result": result,
        "failure_reason": "质量不足",
        "retrospective_content": "复盘",
        "material_url": "https://example.com/review",
    }
    with django_capture_on_commit_callbacks(execute=False) as callbacks:
        preview = services.cli_sensitive_preview(actor, "trial.result", params)
    assert callbacks == []
    assert preview.bindings["trial"][0]["version"] == trial.version
    _, output = services.cli_sensitive_execute(
        actor, "trial.result", preview.canonical_params, key="trial", prepared=None
    )
    assert output["result"] == result


@pytest.mark.django_db
@pytest.mark.parametrize(
    "command", ["acceptance.confirm", "acceptance.customer-return", "acceptance.void"]
)
def test_acceptance_preview_and_execute(domain, command):
    from django.utils import timezone

    from modules.annotation import services
    from modules.annotation.models import AcceptanceBatch

    actor, _, _, project, _ = domain
    project.status = "ACCEPTING"
    project.save(update_fields=["status"])
    batch = AcceptanceBatch.objects.create(
        project=project,
        title="验收",
        delivery_scope="范围",
        amount="10",
        sequence=1,
        status="DRAFT" if command == "acceptance.void" else "INTERNAL_APPROVED",
        recorded_by=actor,
        is_final=True,
    )
    params = {"id": batch.pk, "version": batch.version, "reason": "确认退回"}
    if command == "acceptance.confirm":
        params.update(
            evidence_url="https://example.com/proof", confirmed_on=str(timezone.localdate())
        )
    preview = services.cli_sensitive_preview(actor, command, params)
    _, output = services.cli_sensitive_execute(
        actor, command, preview.canonical_params, key="acceptance", prepared=None
    )
    assert (
        output["status"]
        == {
            "acceptance.confirm": "ACCEPTED",
            "acceptance.customer-return": "NEEDS_CHANGES",
            "acceptance.void": "VOIDED",
        }[command]
    )
    project.refresh_from_db()
    if command == "acceptance.customer-return":
        assert project.status == "OPERATING"


@pytest.mark.django_db
def test_project_void_preview_and_execute(domain):
    from modules.annotation import services

    actor, _, _, project, trial = domain
    trial.delete()
    project.status = "WAITING_TRIAL"
    project.save(update_fields=["status"])
    preview = services.cli_sensitive_preview(
        actor, "project.void", {"id": project.pk, "version": project.version, "reason": "取消"}
    )
    _, output = services.cli_sensitive_execute(
        actor, "project.void", preview.canonical_params, key="void", prepared=None
    )
    assert output["status"] == "VOIDED"


@pytest.mark.django_db
@pytest.mark.parametrize("mutation", ["none", "batch", "permission"])
def test_delivery_plan_revalidates_facts_and_authorization(domain, client, settings, mutation):
    from django.core.cache import cache
    from tests.test_cli_auth import pair, post

    from modules.annotation.models import AcceptanceBatch

    actor, browser, _, project, _ = domain
    settings.MMOS_CLI_INSTANCE_ID = "task2"
    cache.clear()
    project.status = "ESTABLISHED"
    project.save(update_fields=["status"])
    _, tokens = pair(client, browser, ["project:delivery:start"])
    headers = {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}
    response = post(
        client,
        "/api/v1/assistant/plans",
        {
            "command_id": "project.delivery.start",
            "operation_revision": "1",
            "params": {"id": project.pk, "version": project.version, "reason": "开工"},
        },
        **headers,
    )
    assert response.status_code == 200, response.content
    plan = response.json()["data"]
    confirmed = post(browser, f"/api/v1/assistant/plans/{plan['id']}/confirmation", {})
    assert confirmed.status_code == 200, confirmed.content
    if mutation == "batch":
        AcceptanceBatch.objects.create(
            project=project,
            title="新增验收",
            delivery_scope="范围",
            amount="10",
            sequence=1,
            recorded_by=actor,
        )
    elif mutation == "permission":
        from modules.iam.models import LoginGrant

        LoginGrant.objects.filter(user=actor).update(is_active=False)
    result = post(
        client,
        f"/api/v1/assistant/plans/{plan['id']}/execute",
        {"idempotency_key": "start"},
        **headers,
    )
    if mutation == "none":
        assert result.status_code == 200, result.content
        replay = post(
            client,
            f"/api/v1/assistant/plans/{plan['id']}/execute",
            {"idempotency_key": "start"},
            **headers,
        )
        assert replay.json()["data"] == result.json()["data"]
    elif mutation == "batch":
        assert result.json()["error"]["code"] == "PLAN_STALE", result.content
    else:
        assert result.status_code in (401, 403), result.content


@pytest.mark.django_db
def test_direct_initiation_pure_preview(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False
    from django.contrib.auth import get_user_model
    from tests.test_project_review import _qualify_pm_for_direct, _submitted_application

    from modules.annotation import services
    from modules.annotation.models import Project, ProjectInitiationRequest, ProjectTrial

    # Existing public flow fixtures establish actual policy and identity context.
    pmo, pm, application_id, submitted = _submitted_application()
    _qualify_pm_for_direct(pmo, pm)
    row = ProjectInitiationRequest.objects.get(pk=application_id)
    row.details.pop("initiation_entry")
    row.save(update_fields=["details"])
    actor = get_user_model().objects.get(pk=pm.session["_auth_user_id"])
    counts = Project.objects.count(), ProjectTrial.objects.count()
    preview = services.cli_sensitive_preview(
        actor, "application.direct-initiate", {"id": row.pk, "version": submitted["version"]}
    )
    assert counts == (Project.objects.count(), ProjectTrial.objects.count())
    _, output = services.cli_sensitive_execute(
        actor, "application.direct-initiate", preview.canonical_params, key="direct", prepared=None
    )
    assert output["initiation_method"] == "DIRECT"


@pytest.mark.django_db
def test_reassign_binds_target_employment_and_rejects_disabled(domain):
    from ninja.errors import HttpError

    from modules.annotation import services
    from modules.hr.models import Person

    actor, _, _, project, _ = domain
    target = Person.objects.create(
        name="目标PM", employee_no="new-pm", person_type="INTERNAL", status="ACTIVE"
    )
    params = {"id": project.pk, "version": project.version, "pm_id": target.pk, "reason": "改派"}
    preview = services.cli_sensitive_preview(actor, "project.reassign", params)
    assert preview.bindings["target_pm"]["people"][0]["pk"] == target.pk
    target.status = "INACTIVE"
    target.save(update_fields=["status"])
    with pytest.raises(HttpError):
        services.cli_sensitive_preview(actor, "project.reassign", params)


@pytest.mark.django_db
def test_zero_request_binds_unversioned_target(domain):
    from django.utils import timezone
    from ninja.errors import HttpError

    from modules.annotation import services
    from modules.annotation.models import AcceptanceBatch, AcceptanceBillingRequest, AcceptanceEvent

    actor, _, _, project, _ = domain
    project.status = "OPERATING"
    project.save(update_fields=["status"])
    batch = AcceptanceBatch.objects.create(
        project=project,
        sequence=1,
        amount=0,
        workflow_version=2,
        status="ACCEPTED",
        recorded_by=actor,
    )
    event = AcceptanceEvent.objects.create(
        batch=batch, action="APPROVE", before={}, after={}, recorded_by=actor
    )
    row = AcceptanceBillingRequest.objects.create(
        project=project,
        batch=batch,
        customer=project.customer,
        pm=project.pm,
        source_event=event,
        amount=0,
        approved_at=timezone.now(),
        created_by=actor,
    )
    params = {"id": row.pk, "reason": "无需开票"}
    preview = services.cli_sensitive_preview(
        actor, "settlement.billing-request.complete-zero", params
    )
    assert preview.bindings["request"][0]["current_target_amount"] is None
    row.current_target_amount = 1
    row.save(update_fields=["current_target_amount"])
    with pytest.raises(HttpError):
        services.cli_sensitive_preview(actor, "settlement.billing-request.complete-zero", params)
    row.current_target_amount = 0
    row.save(update_fields=["current_target_amount"])
    _, output = services.cli_sensitive_execute(
        actor,
        "settlement.billing-request.complete-zero",
        preview.canonical_params,
        key="zero",
        prepared=None,
    )
    assert output["status"] == "COMPLETED"


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("same_key", [True, False])
def test_delivery_execution_real_postgres_contention(domain, client, settings, same_key):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from types import SimpleNamespace
    from uuid import uuid4

    from django.core.cache import cache
    from django.db import close_old_connections
    from tests.test_cli_auth import pair, post

    from erp_server.cli import CliError
    from modules.assistant.models import CommandExecution, CommandPlan
    from modules.assistant.services import execute_plan
    from modules.iam.models import CliGrant

    _, browser, _, project, _ = domain
    settings.MMOS_CLI_INSTANCE_ID = "task2-concurrency"
    cache.clear()
    project.status = "ESTABLISHED"
    project.save(update_fields=["status"])
    _, tokens = pair(client, browser, ["project:delivery:start"])
    headers = {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}
    response = post(
        client,
        "/api/v1/assistant/plans",
        {
            "command_id": "project.delivery.start",
            "operation_revision": "1",
            "params": {"id": project.pk, "version": project.version, "reason": "开工"},
        },
        **headers,
    )
    assert response.status_code == 200, response.content
    plan = response.json()["data"]
    assert (
        post(browser, f"/api/v1/assistant/plans/{plan['id']}/confirmation", {}).status_code == 200
    )
    grant_id = CommandPlan.objects.get(pk=plan["id"]).grant_id
    barrier = Barrier(2)

    def run(index):
        close_old_connections()
        try:
            grant = CliGrant.objects.select_related("actor").get(pk=grant_id)
            barrier.wait(timeout=10)
            try:
                return execute_plan(
                    SimpleNamespace(auth=grant, request_id=uuid4()),
                    plan["id"],
                    "same" if same_key else f"key{index}",
                )
            except CliError as error:
                return error.code
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(run, range(2)))
    assert sum(isinstance(result, dict) for result in results) == (2 if same_key else 1), results
    assert CommandExecution.objects.count() == 1
    project.refresh_from_db()
    assert project.status == "OPERATING"


@pytest.mark.parametrize(
    "kind,payload,command",
    [
        ("trial", {"can_record_result": True}, "trial.result"),
        (
            "settlement",
            {"can_complete_zero": True, "batch_id": 1},
            "settlement.billing-request.complete-zero",
        ),
    ],
)
def test_sensitive_effective_actions(kind, payload, command):
    from modules.annotation.cli import with_effective_actions

    assert command in with_effective_actions(kind, payload)["effective_actions"]
