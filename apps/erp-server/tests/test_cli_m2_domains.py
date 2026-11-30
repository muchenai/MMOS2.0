import pytest

from modules.annotation import services
from modules.assistant.services import command_specs

pytest_plugins = ["tests.test_cli_auth", "tests.test_cli_writes"]
pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def legacy_browser_settings(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


COMMANDS = (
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
)


@pytest.mark.parametrize("command", COMMANDS)
def test_m2_command_registered(command):
    spec = command_specs().get(command)
    assert spec is not None
    assert spec.risk == "write"
    assert spec.idempotency_mode == "required"


def test_requirement_patch_preserves_unsupplied_fields(writer):
    actor, _, _, body = writer
    original = services.save_requirement(
        actor, {**body, "headcount": 9, "accepts_part_time": True, "daily_hours": "8"}
    )
    _, updated = services.cli_write(
        actor,
        "requirement.update",
        {"id": original.pk, "version": original.version, "accepts_part_time": False},
    )
    original.refresh_from_db()
    assert original.headcount == 9
    assert original.daily_hours == "8"
    assert original.accepts_part_time is False
    assert updated.version == 2


@pytest.mark.parametrize(
    "command,params",
    [
        ("quotation.create", {"project_id": 1, "idempotency_key": ""}),
        ("acceptance.create", {"project_id": 1, "amount": "1", "idempotency_key": ""}),
        ("quotation.update", {"id": 1, "version": 1, "unit_price": 1.5}),
        ("quotation.update", {"id": 1, "version": 1, "unit_price": True}),
        ("acceptance.update", {"id": 1, "version": 1, "amount": 1.5}),
        ("acceptance.update", {"id": 1, "version": 1, "tax_amount": 1.5}),
        ("acceptance.update", {"id": 1, "version": 1, "tax_basis": "UNKNOWN"}),
        ("project.update", {"id": 1, "version": 1, "pm_id": 2}),
        ("project.update", {"id": 1, "version": 1, "status": "VOIDED"}),
    ],
)
def test_fixed_dto_rejects_unsafe_params(command, params):
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        command_specs()[command].input_schema.model_validate(params)


def test_acceptance_patch_preserves_values():
    from tests.test_acceptance_v2 import setup_v2

    from modules.annotation.models import AcceptanceBatch
    from modules.iam.models import User

    _, pm, _, result, _ = setup_v2()
    actor = User.objects.get(pk=pm.session["_auth_user_id"])
    row = AcceptanceBatch.objects.get(pk=result["acceptance_id"])
    row.remarks = "preserved"
    row.save(update_fields=["remarks"])
    reference, _ = services.cli_write(
        actor, "acceptance.update", {"id": row.pk, "version": row.version, "amount": "0.00"}
    )
    row.refresh_from_db()
    assert row.amount == 0
    assert row.quantity_description == "100"
    assert row.remarks == "preserved"
    assert reference == {"id": row.pk}


@pytest.mark.parametrize(
    "legacy,child,submit", [(True, False, False), (False, True, False), (False, False, True)]
)
def test_quotation_create_refuses_implicit_side_effects(legacy, child, submit):
    from uuid import uuid4

    from ninja.errors import HttpError
    from tests.test_quotations import setup_quote

    from modules.iam.models import User

    _, pm, project, _, payload = setup_quote(legacy=legacy)
    if child:
        from modules.annotation.models import Project

        parent = Project.objects.get(pk=project.pk)
        parent.pk = None
        parent.project_code = "PARENT"
        parent.project_name = "Parent"
        parent.save()
        project.project_type = "SUBPROJECT"
        project.parent = parent
        project.requirement = None
        project.save(update_fields=["project_type", "parent", "requirement"])
    actor = User.objects.get(pk=pm.session["_auth_user_id"])
    with pytest.raises(HttpError) as error:
        services.cli_write(
            actor,
            "quotation.create",
            {**payload, "submit": submit, "idempotency_key": str(uuid4())},
        )
    assert error.value.status_code == 409
    project.refresh_from_db()
    assert project.commercial_workflow_version == (1 if legacy else 2)
    from modules.annotation.models import ProjectQuote

    assert not ProjectQuote.objects.filter(project=project).exists()


def test_domain_key_matches_execution_key(client, writer):
    from uuid import uuid4

    from tests.test_cli_writes import create, headers_for

    actor, browser, _, body = writer
    created = create(client, headers_for(client, browser), body).json()["data"]
    from tests.test_cli_auth import post

    response = post(
        client,
        "/api/v1/assistant/commands/requirement.claim/invoke",
        {
            "params": {
                "id": created["id"],
                "version": created["version"],
                "idempotency_key": str(uuid4()),
            },
            "operation_revision": "1",
            "idempotency_key": str(uuid4()),
        },
        **headers_for(client, browser),
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "IDEMPOTENCY_KEY_MISMATCH"


def test_requirement_actions_are_scoped(client, writer):
    from tests.test_cli_auth import post
    from tests.test_cli_writes import create, headers_for

    _, browser, _, body = writer
    created = create(client, headers_for(client, browser), body).json()["data"]

    def read(scopes):
        response = post(
            client,
            "/api/v1/assistant/commands/requirement.get/invoke",
            {"params": {"id": created["id"]}, "operation_revision": "1"},
            **headers_for(client, browser, scopes),
        )
        assert response.status_code == 200, response.content
        return response.json()["data"]["effective_actions"]

    assert read(["requirement:read"]) == []
    assert read(["requirement:read", "requirement:write"]) == ["requirement.update"]


def test_quotation_draft_update_submit_uses_existing_services():
    from uuid import uuid4

    from tests.test_quotations import setup_quote

    from modules.annotation.models import ProjectQuote
    from modules.iam.models import User

    _, pm, project, _, payload = setup_quote()
    actor = User.objects.get(pk=pm.session["_auth_user_id"])
    reference, created = services.cli_write(
        actor, "quotation.create", {**payload, "submit": False, "idempotency_key": str(uuid4())}
    )
    row = ProjectQuote.objects.get(pk=reference["id"])
    assert row.status == "DRAFT"
    _, updated = services.cli_write(
        actor, "quotation.update", {"id": row.pk, "version": row.version, "project_plan": "updated"}
    )
    row.refresh_from_db()
    assert str(row.unit_price) == "1.123456"
    assert row.theoretical_output == payload["theoretical_output"]
    _, submitted = services.cli_write(
        actor,
        "quotation.submit",
        {"id": row.pk, "version": row.version, "idempotency_key": str(uuid4())},
    )
    assert submitted["status"] == "SUBMITTED"
    assert created["status"] == "DRAFT"
    assert updated["project_plan"] == "updated"


def test_acceptance_create_submit_withdraw_and_project_patch():
    from uuid import uuid4

    from tests.test_acceptance_v2 import setup_v2

    from modules.annotation.models import AcceptanceBatch
    from modules.iam.models import User

    _, pm, project, _, payload = setup_v2()
    actor = User.objects.get(pk=pm.session["_auth_user_id"])
    reference, _ = services.cli_write(
        actor, "acceptance.create", {**payload, "idempotency_key": str(uuid4())}
    )
    row = AcceptanceBatch.objects.get(pk=reference["id"])
    services.cli_write(actor, "acceptance.submit", {"id": row.pk, "version": row.version})
    row.refresh_from_db()
    assert row.status == "SUBMITTED"
    services.cli_write(actor, "acceptance.withdraw", {"id": row.pk, "version": row.version})
    row.refresh_from_db()
    assert row.status == "WITHDRAWN"
    before_pm = project.pm_id
    services.cli_write(
        actor,
        "project.update",
        {"id": project.pk, "version": project.version, "key_progress": "progress"},
    )
    project.refresh_from_db()
    assert project.pm_id == before_pm
    assert project.key_progress == "progress"


@pytest.mark.parametrize("dangerous", [False, True])
def test_application_submit_blocks_implicit_direct_only(dangerous):
    from unittest.mock import patch

    from ninja.errors import HttpError
    from tests.test_project_review import _submitted_application

    from modules.annotation.models import ProjectInitiationRequest
    from modules.iam.models import User

    _, pm, application_id, _ = _submitted_application()
    actor = User.objects.get(pk=pm.session["_auth_user_id"])
    row = ProjectInitiationRequest.objects.get(pk=application_id)
    row.status = "EDITING"
    row.details.pop("initiation_entry", None)
    row.save(update_fields=["status", "details"])
    with patch(
        "modules.annotation.use_cases.applications.project_direct_eligibility",
        return_value=dangerous,
    ):
        if dangerous:
            with pytest.raises(HttpError) as error:
                services.cli_write(
                    actor, "application.submit", {"id": row.pk, "version": row.version}
                )
            assert error.value.status_code == 409
            assert "M3" in error.value.message
            row.refresh_from_db()
            assert row.status == "EDITING"
            assert row.project_id is None
        else:
            services.cli_write(actor, "application.submit", {"id": row.pk, "version": row.version})
            row.refresh_from_db()
            assert row.status == "SUBMITTED"
            assert row.project_id is None


def test_application_withdraw_update_preserves_patch():
    from tests.test_project_review import _submitted_application

    from modules.annotation.models import ProjectInitiationRequest
    from modules.iam.models import User

    _, pm, application_id, _ = _submitted_application()
    actor = User.objects.get(pk=pm.session["_auth_user_id"])
    row = ProjectInitiationRequest.objects.get(pk=application_id)
    services.cli_write(
        actor, "application.withdraw", {"id": row.pk, "version": row.version, "reason": "correct"}
    )
    row.refresh_from_db()
    # Old ordinary withdrawals remain editable only through their established states.
    row.status = "EDITING"
    row.save(update_fields=["status"])
    previous = dict(row.snapshot)
    services.cli_write(
        actor, "application.update", {"id": row.pk, "version": row.version, "terminal": ""}
    )
    row.refresh_from_db()
    assert row.snapshot["terminal"] == ""
    assert row.snapshot["project_name"] == previous["project_name"]


def test_application_granular_submit_never_calls_direct():
    from unittest.mock import patch

    from tests.test_project_review import _submitted_application

    from modules.annotation.models import ProjectInitiationRequest
    from modules.iam.models import User

    _, pm, application_id, _ = _submitted_application()
    actor = User.objects.get(pk=pm.session["_auth_user_id"])
    row = ProjectInitiationRequest.objects.get(pk=application_id)
    row.status = "EDITING"
    row.details.pop("initiation_entry", None)
    row.save(update_fields=["status", "details"])
    # Permission infrastructure is tested separately. Exercise the old submit switch itself.
    with (
        patch(
            "modules.annotation.use_cases.applications.business_permissions_enabled",
            return_value=True,
        ),
        patch("modules.annotation.use_cases.applications.require_application_operation"),
        patch("modules.annotation.use_cases.applications.application_operation", return_value=True),
        patch(
            "modules.annotation.use_cases.applications.project_direct_eligibility",
            return_value=True,
        ),
        patch("modules.annotation.use_cases.applications.direct_initiate_application") as direct,
    ):
        services.cli_write(actor, "application.submit", {"id": row.pk, "version": row.version})
    direct.assert_not_called()
    row.refresh_from_db()
    assert row.status == "SUBMITTED"
    assert row.project_id is None


def test_requirement_update_conflict_leaves_data(writer):
    from ninja.errors import HttpError

    actor, _, _, body = writer
    row = services.save_requirement(actor, {**body, "daily_hours": "8"})
    with pytest.raises(HttpError) as error:
        services.cli_write(
            actor,
            "requirement.update",
            {"id": row.pk, "version": row.version + 1, "daily_hours": ""},
        )
    assert error.value.status_code == 409
    row.refresh_from_db()
    assert row.daily_hours == "8"
    assert row.version == 1


def test_claim_uses_one_domain_action_with_non_uuid_key():
    from tests.test_project_review import _submitted_application

    from modules.annotation.models import ProjectInitiationRequest, ProjectRequirement
    from modules.iam.models import User

    _, pm, application_id, _ = _submitted_application()
    actor = User.objects.get(pk=pm.session["_auth_user_id"])
    application = ProjectInitiationRequest.objects.get(pk=application_id)
    services.withdraw_application(
        actor, application_id, {"version": application.version, "reason": "reclaim"}
    )
    row = ProjectRequirement.objects.get(pk=application.requirement_id)
    result_before = ProjectInitiationRequest.objects.count()
    reference, result = services.cli_write(
        actor,
        "requirement.claim",
        {"id": row.pk, "version": row.version, "idempotency_key": "cli-claim-readable-key"},
    )
    assert reference == {"id": result["id"]}
    assert ProjectInitiationRequest.objects.count() == result_before + 1


def test_http_quotation_and_acceptance_outputs(client, settings):
    settings.MMOS_CLI_INSTANCE_ID = "test-instance"
    from tests.test_cli_auth import pair, post
    from tests.test_quotations import setup_quote

    _, pm, project, _, payload = setup_quote()
    _, tokens = pair(client, pm, ["quotation:write", "quotation:read", "quotation:submit"])
    headers = {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}

    def invoke(command, params, key):
        response = post(
            client,
            "/api/v1/assistant/commands/" + command + "/invoke",
            {"params": params, "idempotency_key": key, "operation_revision": "1"},
            **headers,
        )
        assert response.status_code == 200, response.content
        return response.json()["data"]

    created = invoke(
        "quotation.create",
        {**payload, "submit": False, "idempotency_key": "readable-create-key"},
        "readable-create-key",
    )
    updated = invoke(
        "quotation.update",
        {"id": created["quote_id"], "version": created["version"], "unit_price": "1.000001"},
        "patch-quote",
    )
    assert updated["unit_price"] == "1.000001"
    submitted = invoke(
        "quotation.submit",
        {
            "id": updated["quote_id"],
            "version": updated["version"],
            "idempotency_key": "readable-submit-key",
        },
        "readable-submit-key",
    )
    assert submitted["status"] == "SUBMITTED"
    recovered = post(
        client,
        "/api/v1/assistant/executions/lookup",
        {"command_id": "quotation.create", "idempotency_key": "readable-create-key"},
        **headers,
    )
    assert recovered.status_code == 200, recovered.content
    assert recovered.json()["data"]["result"]["status"] == "SUBMITTED"


def test_money_contract_advertises_decimal_string():
    schema = command_specs()["quotation.update"].input_schema.model_json_schema()
    alternatives = schema["properties"]["unit_price"]["anyOf"]
    assert {item["type"] for item in alternatives} == {"string", "null"}


@pytest.mark.parametrize("kind", ["ordinary", "v1", "subproject", "missing"])
def test_quotation_guard_checks_authority_before_policy(kind):
    from django.core.exceptions import PermissionDenied
    from django.http import Http404
    from tests.test_quotations import setup_quote

    from modules.annotation.models import Project
    from modules.iam.models import User

    _, _, project, _, payload = setup_quote(legacy=kind == "v1")
    if kind == "subproject":
        parent = Project.objects.get(pk=project.pk)
        parent.pk = None
        parent.project_code = "PARENT"
        parent.project_name = "Parent"
        parent.save()
        project.project_type = "SUBPROJECT"
        project.parent = parent
        project.requirement = None
        project.save(update_fields=["project_type", "parent", "requirement"])
    actor = User.objects.create_user(username="no-project-access")
    if kind == "missing":
        payload["project_id"] = project.pk + 100000
    with pytest.raises((PermissionDenied, Http404)):
        services.cli_write(actor, "quotation.create", {**payload, "submit": False})


def test_requirement_patch_checks_permission_before_object_lookup(writer):
    from django.core.exceptions import PermissionDenied

    from modules.iam.models import User

    actor, _, _, body = writer
    row = services.save_requirement(actor, body)
    other = User.objects.create_user(username="no-requirement-access")
    for object_id in (row.pk, row.pk + 100000):
        with pytest.raises(PermissionDenied):
            services.cli_write(
                other, "requirement.update", {"id": object_id, "version": 1, "name": "invisible"}
            )


def test_write_manifest_declares_key_format_and_domain_mapping():
    for command in COMMANDS:
        manifest = command_specs()[command].manifest()
        key = manifest["idempotency_key_schema"]
        assert manifest["idempotency_mode"] == "required"
        assert key["minLength"] == 1
        assert key["pattern"] == r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$"
        if command in {
            "requirement.claim",
            "quotation.create",
            "quotation.submit",
            "acceptance.create",
        }:
            assert manifest["domain_idempotency_key"] == {
                "parameter": "idempotency_key",
                "mapping": "identity",
                "must_match": True,
            }
    assert (
        command_specs()["acceptance.create"].manifest()["idempotency_key_schema"]["maxLength"] == 64
    )


def test_only_registered_scope_approved_candidates_are_returned():
    from modules.annotation.cli import with_effective_actions
    from modules.assistant.services import scope_effective_actions

    for kind in ("application", "quotation"):
        result = with_effective_actions(
            kind,
            {
                "project_type": "SUBPROJECT",
                "can_edit": True,
                "can_submit": True,
                "can_direct_initiate": True,
            },
        )
        assert result["effective_actions"] == []
    result = scope_effective_actions(
        {"effective_actions": ["project.update", "project.void", "unknown"]}, ["project:write"]
    )
    assert result["effective_actions"] == ["project.update"]


@pytest.mark.parametrize("revision", [None, "outdated"])
def test_write_revision_is_explicit_before_side_effects(client, writer, revision):
    from tests.test_cli_auth import post
    from tests.test_cli_writes import headers_for

    from modules.annotation.models import ProjectRequirement

    _, browser, _, body = writer
    payload = {"params": body, "idempotency_key": "revision-check"}
    if revision is not None:
        payload["operation_revision"] = revision
    response = post(
        client,
        "/api/v1/assistant/commands/requirement.create/invoke",
        payload,
        **headers_for(client, browser),
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "CONTRACT_MISMATCH"
    assert not ProjectRequirement.objects.exists()


@pytest.mark.parametrize("workflow", [1, 2])
@pytest.mark.parametrize("restriction", ["no_project", "no_acceptance", "outside_scope", "missing"])
def test_acceptance_patch_preserves_domain_hidden_errors(settings, workflow, restriction):
    from django.core.exceptions import PermissionDenied
    from django.http import Http404
    from tests.test_granular_acceptance import facts

    from granular_helpers import grant_operation
    from granular_settlement_helpers import create_settlement_context
    from modules.iam.models import PermissionScope

    ctx = create_settlement_context(settings)
    ctx.project.commercial_workflow_version = workflow
    ctx.project.save(update_fields=["commercial_workflow_version"])
    ctx.batch.workflow_version = workflow
    ctx.batch.save(update_fields=["workflow_version"])
    grant_operation(ctx.person, "annotation.edit_acceptance", "self")
    if restriction != "no_acceptance":
        grant_operation(ctx.person, "annotation.view_acceptance", "self")
    if restriction == "no_project":
        PermissionScope.objects.filter(permission__codename="view_project").delete()
    if restriction == "outside_scope":
        ctx.project.pm = ctx.other_person
        ctx.project.save(update_fields=["pm"])
    object_id = ctx.batch.pk if restriction != "missing" else ctx.batch.pk + 1000
    before = facts(ctx)
    payload = {
        "version": ctx.batch.version,
        "title": "changed",
        "delivery_scope": "scope",
        "amount": "99.00",
    }
    with pytest.raises((PermissionDenied, Http404)) as original:
        services.acceptance_update(ctx.actor, object_id, payload)
    with pytest.raises(type(original.value)):
        services.cli_write(
            ctx.actor,
            "acceptance.update",
            {"id": object_id, "version": ctx.batch.version, "title": "changed"},
        )
    assert facts(ctx) == before


def test_requirement_list_actions_follow_live_scopes(client, writer):
    from tests.test_cli_auth import post
    from tests.test_cli_writes import headers_for

    actor, browser, _, body = writer
    requirement = services.save_requirement(actor, body)
    requirement.status = "DRAFT"
    requirement.save(update_fields=["status"])
    for scopes, expected in (
        (
            ["requirement:read", "requirement:write", "requirement:submit"],
            ["requirement.update", "requirement.submit"],
        ),
        (["requirement:read", "requirement:submit"], ["requirement.submit"]),
        (["requirement:read"], []),
    ):
        response = post(
            client,
            "/api/v1/assistant/commands/requirement.list/invoke",
            {"params": {}, "operation_revision": "1"},
            **headers_for(client, browser, scopes),
        )
        assert response.status_code == 200, response.content
        row = response.json()["data"]["items"][0]
        assert row["can_edit"] and row["can_submit"]
        assert row["effective_actions"] == expected


@pytest.mark.parametrize(
    "kind", ["project", "requirement", "application", "quotation", "acceptance"]
)
def test_page_actions_use_each_item_capabilities(kind):
    from modules.annotation.cli import with_effective_actions
    from modules.assistant.services import scope_effective_actions

    page = {
        "items": [
            {"can_edit": True, "can_submit": True, "can_update_progress": True},
            {"project_type": "SUBPROJECT", "can_edit": True, "can_submit": True},
            {"can_edit": False, "can_submit": False, "status": "SUBMITTED"},
            {"status": "DRAFT"},
        ],
        "count": 4,
    }
    result = with_effective_actions(kind, page)
    expected = ["project.update"] if kind == "project" else [kind + ".update", kind + ".submit"]
    assert result["items"][0]["effective_actions"] == expected
    assert result["items"][1]["effective_actions"] == (
        [] if kind in {"project", "application", "quotation"} else expected
    )
    assert result["items"][2]["effective_actions"] == []
    assert result["items"][3]["effective_actions"] == []
    scoped = scope_effective_actions(result, [kind + ":write"])
    assert scoped["items"][0]["effective_actions"] == [kind + ".update"]
    assert scope_effective_actions(result, [kind + ":read"])["items"][0]["effective_actions"] == []
