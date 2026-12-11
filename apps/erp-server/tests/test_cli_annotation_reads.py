import pytest
from pydantic import ValidationError

from modules.annotation.cli import cli_operations, cli_read

MATRIX = {
    "requirement.list": ("requirements", {}),
    "requirement.available": ("available_requirements", {}),
    "requirement.get": ("requirement_detail", {"id": 21}),
    "application.list": ("applications", {}),
    "application.get": ("application_detail", {"id": 21}),
    "application.summary": ("application_summary", {}),
    "project.history": ("project_history", {"id": 21}),
    "project.summary": ("project_overview_summary", {}),
    "trial.list": ("trials", {}),
    "trial.get": ("trial_detail", {"project_id": 21}),
    "trial.summary": ("trial_summary", {}),
    "quotation.list": ("quotations", {}),
    "quotation.get": ("quotation_detail", {"id": 21}),
    "acceptance.list": ("acceptance_list", {}),
    "acceptance.get": ("acceptance_detail", {"id": 21}),
    "settlement.invoices": ("settlement_invoices", {}),
    "settlement.receipts": ("settlement_receipts", {}),
    "settlement.receivables": ("settlement_receivables", {"outstanding_only": True}),
    "settlement.summary": ("project_settlement_summary", {"project_id": 21}),
    "settlement.billing-requests": ("billing_requests", {}),
}


@pytest.mark.parametrize("command", MATRIX)
def test_reads_use_public_domain_services_and_bounded_dtos(command, mocker):
    spec = {item.command_id: item for item in cli_operations()}[command]
    service, supplied = MATRIX[command]
    params = spec.input_schema.model_validate(supplied).model_dump()
    query = mocker.patch(
        "modules.annotation.services." + service, return_value={"count": 3, "items": []}
    )
    actor = object()
    result = cli_read(actor, command, params)
    if "id" in params:
        query.assert_called_once_with(actor, params["id"])
    elif command in {"trial.get", "settlement.summary"}:
        query.assert_called_once_with(actor, params["project_id"])
    else:
        query.assert_called_once_with(actor, **params)
    if "offset" in params:
        assert result["has_more"] is True
        assert result["next_offset"] == params["offset"]
        assert result["pages_read"] == 1
    with pytest.raises(ValidationError):
        spec.input_schema.model_validate({**supplied, "unapproved_field": True})


def test_settlement_projection_preserves_null_and_decimal():
    spec = {item.command_id: item for item in cli_operations()}["settlement.summary"]
    from decimal import Decimal

    data = dict(
        project_id=2,
        project_status="OPERATING",
        project_version=1,
        currency="CNY",
        acceptance_summary="",
        invoice_status="HIDDEN",
        receipt_status="HIDDEN",
        accepted_amount=None,
        invoiced_amount=Decimal("1.25"),
        can_view_finance=False,
        can_create_acceptance=False,
        batches=[],
        lifecycle_actions=[],
    )
    output = spec.output_schema.model_validate(data).model_dump(mode="json")
    assert output["accepted_amount"] is None
    assert output["invoiced_amount"] == "1.25"
    assert output["effective_actions"] == []


pytest_plugins = ["tests.test_granular_project_operations"]


@pytest.mark.django_db
@pytest.mark.parametrize(
    "command", [command for command in MATRIX if command not in {"quotation.get", "acceptance.get"}]
)
def test_real_read_projection_matches_reviewed_browser_fields(ctx, command):
    from modules.annotation import (
        acceptance_schemas,
        quotation_schemas,
        schemas,
        settlement_schemas,
    )
    from modules.annotation.delivery_schemas import ProjectSettlementSummary

    ctx.actor.is_superuser = True
    ctx.actor.save(update_fields=["is_superuser"])
    spec = {item.command_id: item for item in cli_operations()}[command]
    _, params = MATRIX[command]
    params = dict(params)
    if "id" in params:
        params["id"] = {
            "requirement.get": ctx.requirement.pk,
            "application.get": ctx.application.pk,
            "project.history": ctx.project.pk,
        }[command]
    if "project_id" in params:
        params["project_id"] = ctx.project.pk
    arguments = spec.input_schema.model_validate(params).model_dump()
    result = cli_read(ctx.actor, command, arguments)
    projected = spec.output_schema.model_validate(result).model_dump(mode="json")
    assert projected is not None
    browser_types = {
        "requirement.list": schemas.RequirementPage,
        "requirement.available": schemas.RequirementPage,
        "requirement.get": schemas.RequirementOut,
        "application.list": schemas.InitiationApplicationPage,
        "application.get": schemas.InitiationApplicationOut,
        "project.history": schemas.ProjectHistory,
        "project.summary": schemas.ProjectOverviewSummary,
        "trial.list": schemas.TrialPage,
        "trial.get": schemas.TrialOut,
        "quotation.list": quotation_schemas.QuotationPage,
        "acceptance.list": acceptance_schemas.AcceptancePage,
        "settlement.invoices": settlement_schemas.SettlementInvoicePage,
        "settlement.receipts": settlement_schemas.SettlementReceiptPage,
        "settlement.receivables": settlement_schemas.SettlementReceivablePage,
        "settlement.summary": ProjectSettlementSummary,
    }
    if command not in browser_types:
        return
    browser = browser_types[command].model_validate(result).model_dump(mode="json")

    def shared(actual, expected):
        if isinstance(expected, dict):
            for key, value in expected.items():
                if key in actual:
                    shared(actual[key], value)
        elif isinstance(expected, list):
            assert len(actual) == len(expected)
            for left, right in zip(actual, expected, strict=True):
                shared(left, right)
        else:
            assert actual == expected

    shared(projected, browser)


@pytest.mark.django_db
def test_trial_scope_excludes_self_and_honors_person_deny(ctx):
    from granular_helpers import grant_operation
    from modules.annotation.models import Project, ProjectTrial

    other_project = Project.objects.create(
        project_code="OTHER",
        project_name="另一项目",
        customer=ctx.customer,
        requirement=ctx.requirement,
        pm=ctx.other_person,
        is_legacy=False,
        status="TRIAL",
    )
    other_trial = ProjectTrial.objects.create(project=other_project, status="IN_PROGRESS")
    grant_operation(ctx.person, "annotation.view_project", "all")
    grant_operation(ctx.person, "annotation.view_trial", "all")
    grant_operation(ctx.person, "annotation.view_trial", "self", effect="deny")
    params = {"offset": 0, "limit": 50, "status": None}
    result = cli_read(ctx.actor, "trial.list", params)
    assert [row["trial_id"] for row in result["items"]] == [other_trial.pk]
    assert cli_read(ctx.actor, "trial.summary", {})["in_progress"] == 1
    grant_operation(ctx.person, "annotation.view_trial", "all", effect="deny")
    assert cli_read(ctx.actor, "trial.list", params)["count"] == 0
    assert cli_read(ctx.actor, "trial.summary", {})["in_progress"] == 0


@pytest.mark.django_db
def test_available_requirements_does_not_grant_customer_management(ctx):
    from django.core.exceptions import PermissionDenied

    from granular_helpers import grant_operation
    from modules.annotation import services

    grant_operation(ctx.person, "annotation.view_available_requirements", "all")
    result = cli_read(ctx.actor, "requirement.available", {"offset": 0, "limit": 50, "search": ""})
    assert result["count"] == 1
    with pytest.raises(PermissionDenied):
        services.customers(ctx.actor)


def test_read_output_accepts_unknown_status_without_inventing_actions():
    from modules.annotation.cli_schemas import CliRequirementListItem

    output = CliRequirementListItem.model_validate(
        dict(
            id=1,
            requirement_code="REQ",
            name="需求",
            customer_id=None,
            business_type="",
            confidentiality_level="",
            status="FUTURE_STATUS",
            version=1,
            injected_internal_field="secret",
        )
    ).model_dump()
    assert output["status"] == "FUTURE_STATUS"
    assert output["effective_actions"] == []
    assert "injected_internal_field" not in output


@pytest.mark.parametrize(
    "name",
    [
        "CliInitiationApplicationOut",
        "CliHistoryApplicationOut",
        "CliOperationEntry",
        "CliQuotationEventOut",
        "CliAcceptanceEventOut",
        "CliAcceptanceOut",
        "CliProjectHistory",
        "CliProjectSettlementSummary",
    ],
)
def test_nested_cli_contract_has_no_open_json_objects(name):
    from modules.annotation import cli_schemas

    schema = getattr(cli_schemas, name).model_json_schema()

    def check(node):
        if isinstance(node, dict):
            assert not (node.get("type") == "object" and node.get("additionalProperties") is True)
            for value in node.values():
                check(value)
        elif isinstance(node, list):
            for value in node:
                check(value)

    check(schema)


@pytest.mark.parametrize(
    ("stored", "expected"),
    [
        ({}, {}),
        ({"project_name": "旧草稿", "parent_id": 4}, {"project_name": "旧草稿", "parent_id": 4}),
        (
            {
                "parent_id": 4,
                "parent_version": 2,
                "snapshot": {"security_level": "L2", "unit_price": "12.50"},
            },
            {"parent_id": 4, "parent_version": 2, "snapshot": {"security_level": "L2"}},
        ),
    ],
)
def test_application_inheritance_projects_stored_shapes(stored, expected):
    from pydantic import TypeAdapter

    from modules.annotation.cli_schemas import CliInitiationApplicationOut

    field = CliInitiationApplicationOut.model_fields["inheritance_snapshot"]
    inherited = TypeAdapter(field.rebuild_annotation()).validate_python(stored)
    assert inherited.model_dump(mode="json") == expected


def test_application_nested_whitelist_preserves_business_fields_and_missing_values():
    from modules.annotation.cli_schemas import CliApplicationSnapshot

    output = CliApplicationSnapshot.model_validate(
        dict(
            project_name="项目",
            pm_id=12,
            task_type="文本",
            customer_id=3,
            start_date="2026-11-01",
            terminal="平台",
            pa_ids=[4],
            qa_lead_ids=[],
            key_progress="",
            unknown="secret",
            pa_people=[{"id": 4, "name": "张三", "internal_secret": "secret"}],
            requirement={"name": "需求", "storage_key": "secret"},
        )
    ).model_dump(mode="json")
    assert output["project_name"] == "项目"
    assert output["pa_people"] == [{"id": 4, "name": "张三"}]
    assert output["requirement"] == {"name": "需求"}
    assert output["key_progress"] == ""
    assert "unknown" not in output
    assert "version" not in output


@pytest.mark.django_db
@pytest.mark.parametrize("command", ["quotation.get", "approval.get"])
@pytest.mark.parametrize("with_source", [False, True])
def test_real_quote_events_keep_typed_sources_and_money(settings, command, with_source):
    from tests.test_approval_read_performance import approval_context

    from modules.annotation.models import ProjectQuote
    from modules.annotation.use_cases.quotations import quote_snapshot, record_quote_event
    from modules.approval import services as approvals
    from modules.assistant.services import command_specs

    actor, _, project, tasks = approval_context(settings, True)
    quote = ProjectQuote.objects.get(project=project, is_legacy=False)
    before = quote_snapshot(quote)
    if with_source:
        quote.details = {
            "source": {
                "project_id": project.pk,
                "project_name": project.project_name,
                "trial_id": None,
                "storage_key": "must-not-leak",
            }
        }
        quote.save(update_fields=["details"])
    record_quote_event(actor, quote, "EDIT", before=before)
    if command == "quotation.get":
        result = cli_read(actor, command, {"id": quote.pk})
    else:
        result = approvals.todo_detail(actor, tasks[0].pk)
    projected = (
        command_specs()[command].output_schema.model_validate(result).model_dump(mode="json")
    )
    quotation = projected if command == "quotation.get" else projected["quotation"]
    event = quotation["events"][0]
    assert event["before"]["source"] == {}
    assert event["before"]["unit_price"] == before["unit_price"]
    assert event["after"]["unit_price"] == before["unit_price"]
    assert event["after"]["signing_required_at_review"] is None
    if with_source:
        assert event["after"]["source"] == {
            "project_id": project.pk,
            "project_name": project.project_name,
            "trial_id": None,
        }
    else:
        assert event["after"]["source"] == {}
