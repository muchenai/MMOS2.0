"""Explicit domain-owned DTOs for delegated read commands."""

from contextlib import nullcontext
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from ninja import Schema
from pydantic import Field

from erp_server.business import PositiveId, StrictSchema
from erp_server.command_contracts import OperationSpec
from modules.iam.types import FinanceFieldAccessMap

from . import cli_schemas as dto
from .models.acceptance import AcceptanceStatus
from .models.trials import TrialStatus
from .project_status import ProjectStatus
from .quotation_schemas import QuotationStageFilter
from .use_cases.settlement_scope import project_scoped_settlements


class ProjectListInput(StrictSchema):
    search: Annotated[str, Field(max_length=200)] = ""
    offset: Annotated[int, Field(ge=0, le=100000)] = 0
    limit: Annotated[int, Field(ge=1, le=100)] = 50


class ProjectGetInput(StrictSchema):
    id: PositiveId


class ApplicationGetInput(ProjectGetInput):
    submission_round: PositiveId | None = None


class QuotationContextInput(StrictSchema):
    project_id: PositiveId


class CliParent(Schema):
    project_id: int
    project_code: str
    project_name: str


class RequirementOcrInput(StrictSchema):
    ocr_source_file_ids: list[PositiveId] = Field(min_length=1, max_length=10)


class OcrImageOut(Schema):
    file_id: int
    raw_text: str
    suggestions: dict[str, str]


class RequirementOcrOut(Schema):
    images: list[OcrImageOut]
    ocr_receipt: str


class CliProjectOut(Schema):
    pending_deferred_price: bool = Field(default_factory=bool)
    editable_fields: list[str] = Field(default_factory=list)
    requires_trial: bool | None = None
    quotation_timing: str = ""
    project_id: int
    project_code: str
    project_name: str
    project_type: str
    parent: CliParent | None
    requirement_id: int | None
    status: str
    version: int
    commercial_workflow_version: int
    non_applicable_stages: list[str]
    customer_name: str
    pm_name: str
    created_at: datetime
    updated_at: datetime
    can_view_finance: bool
    effective_actions: list[str] = Field(default_factory=list)


class CliProjectPage(Schema):
    count: int
    items: list[CliProjectOut]
    has_more: bool
    truncated: bool = False
    pages_read: int = 1
    next_offset: int | None


class CliQuotationSource(Schema):
    manual_closure_id: int | None = None
    project_type: str
    project_id: int
    project_code: str
    project_name: str
    requirement_id: int | None
    initiation_id: int | None
    trial_id: int | None


class CliQuote(Schema):
    quote_id: int
    project_type: str
    source_type: str
    source_application_id: int | None
    status: str
    round: int
    version: int
    currency: str
    unit_price: Decimal | None
    pricing_method: str | None
    requires_signing_confirmation: bool
    signing_confirmation_result: str


class CliQuotationCapabilities(Schema):
    can_create: bool
    can_edit: bool
    can_submit: bool
    can_review: bool
    can_requote: bool
    can_confirm_signing: bool


class CliQuotationContext(Schema):
    project_id: int
    commercial_workflow_version: int
    flow_revision: int
    requires_signing_confirmation: bool
    eligible: bool
    blocked_reason: str
    source: CliQuotationSource
    latest_quote: CliQuote | None
    pricing_methods: list[str]
    capabilities: CliQuotationCapabilities
    effective_actions: list[str] = Field(default_factory=list)


def _base_operations():
    return (
        OperationSpec(
            "project.list",
            ("project", "list"),
            "project:read",
            ProjectListInput,
            CliProjectPage,
            "GET /api/v1/annotation-projects/projects",
            pagination_mode="offset",
        ),
        OperationSpec(
            "project.get",
            ("project", "get"),
            "project:read",
            ProjectGetInput,
            CliProjectOut,
            "GET /api/v1/annotation-projects/projects/{project_id}",
        ),
        OperationSpec(
            "quotation.context",
            ("quotation", "context"),
            "quotation:read",
            QuotationContextInput,
            CliQuotationContext,
            "GET /api/v1/annotation-projects/projects/{project_id}/quotation-context",
        ),
    )


def _base_read(actor, command_id, params):
    from . import services

    if command_id == "project.list":
        data = services.projects(actor, **params)
        next_offset = params["offset"] + len(data["items"])
        return {
            **data,
            "has_more": next_offset < data["count"],
            "next_offset": next_offset if next_offset < data["count"] else None,
        }
    if command_id == "project.get":
        return services.project_detail(actor, params["id"])
    if command_id == "quotation.context":
        return services.quotation_context(actor, params["project_id"])
    raise ValueError("Unknown CLI domain operation")


# Each command has a fixed public service and a reviewed DTO projection.


class EmptyInput(StrictSchema):
    pass


class RequirementListInput(ProjectListInput):
    status: Literal["DRAFT", "INCOMPLETE", "AVAILABLE", "CLAIMING", "CLAIMED", "OFFLINE"] | None = (
        None
    )


class ApplicationListInput(ProjectListInput):
    stage: Literal["ACTIONABLE", "PENDING", "APPROVED"] | None = None
    pm_id: PositiveId | None = None


class TrialListInput(StrictSchema):
    offset: Annotated[int, Field(ge=0, le=100000)] = 0
    limit: Annotated[int, Field(ge=1, le=100)] = 50
    status: TrialStatus | None = None


class QuotationListInput(ProjectListInput):
    stage: QuotationStageFilter | None = None


class SettlementListInput(ProjectListInput):
    project_id: PositiveId | None = None


class ReceivableListInput(SettlementListInput):
    outstanding_only: bool = False
    overdue_only: bool = False


class AcceptanceListInput(SettlementListInput):
    status: AcceptanceStatus | None = None
    stage: Literal["ALL", "REVIEW", "CHANGES", "ACCEPTED"] = "ALL"


class BillingListInput(SettlementListInput):
    billing_request_id: PositiveId | None = None
    status: Literal["PENDING", "COMPLETED"] | None = None


class ProjectSummaryInput(StrictSchema):
    mine: bool = False
    search: Annotated[str, Field(max_length=200)] = ""
    status: ProjectStatus | Literal["SUBMITTED"] | None = None


class PageMetadata(Schema):
    count: int
    has_more: bool
    truncated: bool = False
    pages_read: int = 1
    next_offset: int | None


class CustomerOption(Schema):
    id: int
    label: str


class CustomerOptionPage(PageMetadata):
    items: list[CustomerOption]


class RequirementPage(PageMetadata):
    items: list[dto.CliRequirementListItem]


class ApplicationPage(PageMetadata):
    items: list[dto.CliInitiationApplicationOut]


class TrialPage(PageMetadata):
    items: list[dto.CliTrialListItem]


class QuotationPage(PageMetadata):
    summary: dict[str, int]
    items: list[dto.CliQuotationListItem]


class AcceptancePage(PageMetadata):
    summary: dict[str, int]
    items: list[dto.CliAcceptanceOut]


class InvoicePage(PageMetadata):
    items: list[dto.CliSettlementInvoiceOut]


class ReceiptPage(PageMetadata):
    items: list[dto.CliSettlementReceiptOut]


class ReceivablePage(PageMetadata):
    items: list[dto.CliSettlementReceivableOut]


class BillingPage(PageMetadata):
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    summary: dict[str, int]
    items: list[dto.CliBillingRequestOut]


_READS = (
    (
        "requirement.list",
        RequirementListInput,
        RequirementPage,
        "requirements",
        "requirements",
        None,
    ),
    (
        "requirement.available",
        ProjectListInput,
        RequirementPage,
        "available_requirements",
        "requirements/available",
        None,
    ),
    (
        "requirement.get",
        ProjectGetInput,
        dto.CliRequirementOut,
        "requirement_detail",
        "requirements/{id}",
        "id",
    ),
    (
        "application.list",
        ApplicationListInput,
        ApplicationPage,
        "applications",
        "applications",
        None,
    ),
    (
        "application.get",
        ApplicationGetInput,
        dto.CliInitiationApplicationOut,
        "application_detail",
        "applications/{id}",
        "id",
    ),
    (
        "application.summary",
        EmptyInput,
        dto.CliApplicationSummary,
        "application_summary",
        "applications/summary",
        None,
    ),
    (
        "project.history",
        ProjectGetInput,
        dto.CliProjectHistory,
        "project_history",
        "projects/{id}/history",
        "id",
    ),
    (
        "project.summary",
        ProjectSummaryInput,
        dto.CliProjectOverviewSummary,
        "project_overview_summary",
        "projects/overview-summary",
        None,
    ),
    ("trial.list", TrialListInput, TrialPage, "trials", "trials", None),
    (
        "trial.get",
        QuotationContextInput,
        dto.CliTrialOut,
        "trial_detail",
        "projects/{project_id}/trial",
        "project_id",
    ),
    ("trial.summary", EmptyInput, dto.CliTrialSummary, "trial_summary", "trials/summary", None),
    ("quotation.list", QuotationListInput, QuotationPage, "quotations", "quotations", None),
    (
        "quotation.get",
        ProjectGetInput,
        dto.CliQuotationOut,
        "quotation_detail",
        "quotations/{id}",
        "id",
    ),
    (
        "acceptance.list",
        AcceptanceListInput,
        AcceptancePage,
        "acceptance_list",
        "acceptances",
        None,
    ),
    (
        "acceptance.get",
        ProjectGetInput,
        dto.CliAcceptanceOut,
        "acceptance_detail",
        "acceptances/{id}",
        "id",
    ),
    (
        "settlement.invoices",
        SettlementListInput,
        InvoicePage,
        "settlement_invoices",
        "settlement/invoices",
        None,
    ),
    (
        "settlement.receipts",
        SettlementListInput,
        ReceiptPage,
        "settlement_receipts",
        "settlement/receipts",
        None,
    ),
    (
        "settlement.receivables",
        ReceivableListInput,
        ReceivablePage,
        "settlement_receivables",
        "settlement/receivables",
        None,
    ),
    (
        "settlement.summary",
        QuotationContextInput,
        dto.CliProjectSettlementSummary,
        "project_settlement_summary",
        "projects/{project_id}/settlement-summary",
        "project_id",
    ),
    (
        "settlement.billing-requests",
        BillingListInput,
        BillingPage,
        "billing_requests",
        "billing-requests",
        None,
    ),
)


def cli_operations():
    from . import (
        cli_customers,
        cli_execution,
        cli_finance_extra,
        cli_operating,
        cli_output_attendance,
        cli_project_extra,
    )
    from .cli_finance import legacy_operations
    from .cli_finance import operations as finance_operations
    from .cli_sensitive import operations as sensitive_operations
    from .cli_writes import WRITE_INPUTS

    references = {
        "requirement.create": "POST requirements",
        "requirement.update": "PATCH requirements/{requirement_id}",
        "requirement.submit": "POST requirements/{requirement_id}/submit",
        "requirement.claim": "POST requirements/{requirement_id}/claim",
        "application.update": "PATCH applications/{application_id}",
        "application.submit": "POST applications/{application_id}/submit",
        "application.withdraw": "POST applications/{application_id}/withdraw",
        "quotation.create": "POST quotations",
        "quotation.update": "PATCH quotations/{quote_id}",
        "quotation.submit": "POST quotations/{quote_id}/submit",
        "acceptance.create": "POST acceptances",
        "acceptance.update": "PATCH acceptances/{acceptance_id}",
        "acceptance.submit": "POST acceptances/{acceptance_id}/submit",
        "acceptance.withdraw": "POST acceptances/{acceptance_id}/withdraw",
        "project.update": "PATCH projects/{project_id}",
    }
    outputs = {
        "requirement": dto.CliRequirementOut,
        "application": dto.CliInitiationApplicationOut,
        "quotation": dto.CliQuotationOut,
        "acceptance": dto.CliAcceptanceOut,
        "project": CliProjectOut,
    }
    return (
        tuple(
            OperationSpec(
                command,
                tuple(command.split(".")),
                command.split(".")[0] + (":submit" if command.endswith(".submit") else ":write"),
                input_schema,
                outputs["application" if command == "requirement.claim" else command.split(".")[0]],
                references[command].replace(" ", " /api/v1/annotation-projects/", 1),
                risk="write",
                idempotency_mode="required",
                idempotency_key_schema={
                    "type": "string",
                    "pattern": r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$",
                    "minLength": 1,
                    "maxLength": 64 if command == "acceptance.create" else 128,
                },
                domain_idempotency_parameter="idempotency_key"
                if "idempotency_key" in input_schema.model_fields
                else None,
            )
            for command, input_schema in WRITE_INPUTS.items()
        )
        + (
            OperationSpec(
                "requirement.attachment.ocr-extract",
                ("requirement", "attachment", "ocr-extract"),
                "requirement:ocr",
                RequirementOcrInput,
                RequirementOcrOut,
                "POST /api/v1/assistant/commands/requirement.attachment.ocr-extract/invoke",
            ),
            OperationSpec(
                "requirement.options",
                ("requirement", "options"),
                "requirement:read",
                ProjectListInput,
                CustomerOptionPage,
                "GET /api/v1/annotation-projects/options/customers",
                pagination_mode="offset",
            ),
        )
        + sensitive_operations()
        + legacy_operations()
        + finance_operations()
        + _base_operations()
        + tuple(
            OperationSpec(
                command,
                tuple(command.split(".")),
                command.split(".")[0] + ":read",
                input_schema,
                output_schema,
                "GET /api/v1/annotation-projects/" + path,
                pagination_mode="offset" if "offset" in input_schema.model_fields else "none",
            )
            for command, input_schema, output_schema, service, path, key in _READS
        )
        + cli_project_extra.operations()
        + cli_execution.operations()
        + cli_output_attendance.operations()
        + cli_operating.operations()
        + cli_finance_extra.operations()
        + cli_customers.operations()
    )


def cli_read(actor, command_id, params):
    from . import (
        cli_customers,
        cli_execution,
        cli_finance_extra,
        cli_operating,
        cli_output_attendance,
        cli_project_extra,
        services,
    )

    for adapter in (
        cli_project_extra,
        cli_execution,
        cli_output_attendance,
        cli_operating,
        cli_finance_extra,
        cli_customers,
    ):
        if command_id in adapter.READ_IDS:
            return adapter.cli_read(actor, command_id, params)

    if command_id == "requirement.attachment.ocr-extract":
        from modules.integration.services import recognize_requirement_images

        return recognize_requirement_images(actor, params["ocr_source_file_ids"])
    if command_id == "requirement.options":
        result = services.options(actor, "customers", **params)
        next_offset = params["offset"] + len(result["items"])
        return {
            **result,
            "has_more": next_offset < result["count"],
            "next_offset": next_offset if next_offset < result["count"] else None,
        }
    for command, _input_schema, _output_schema, service, _path, key in _READS:
        if command != command_id:
            continue
        query = getattr(services, service)
        scope = project_scoped_settlements() if command.startswith("settlement.") else nullcontext()
        with scope:
            result = query(actor, params[key]) if key else query(actor, **params)
        if command == "application.get" and (
            result.get("has_application_files") or params.get("submission_round")
        ):
            result["attachment_round"] = params.get("submission_round")
            result["attachments"] = services.read_requirement_files(
                actor,
                None,
                application_id=params["id"],
                submission_round=params.get("submission_round"),
            )
        result = with_effective_actions(command.split(".")[0], result)
        if "offset" in params:
            next_offset = params["offset"] + len(result["items"])
            return {
                **result,
                "has_more": next_offset < result["count"],
                "next_offset": next_offset if next_offset < result["count"] else None,
                "pages_read": 1,
                "truncated": False,
            }
        return result
    return with_effective_actions(command_id.split(".")[0], _base_read(actor, command_id, params))


def with_effective_actions(kind, result):
    """Domain candidates use the same live capability projection as ERP."""

    if isinstance(result, dict) and "items" in result:
        return {
            **result,
            "items": [with_effective_actions(kind, item) for item in result["items"]],
        }

    def get(name, default=None):
        return (
            result.get(name, default)
            if isinstance(result, dict)
            else getattr(result, name, default)
        )

    capabilities = get("capabilities", {})
    child = (
        get("project_type") == "SUBPROJECT"
        or (get("source") or {}).get("project_type") == "SUBPROJECT"
    )
    candidates = []
    if kind == "project":
        for flag, action in (("can_reassign", "reassign"),):
            if get(flag):
                candidates.append("project." + action)
        candidates.extend(
            "project.delivery." + action.lower().replace("_", "-")
            for action in get("lifecycle_actions", [])
        )
        editable_fields = get("editable_fields")
        if editable_fields is not None:
            if editable_fields:
                candidates.append("project.update")
        elif get("can_edit_basics") or get("can_update_progress"):
            candidates.append("project.update")
        if get("can_create_acceptance") and not get("pending_deferred_price"):
            candidates.append("acceptance.create")
    elif kind == "trial":
        if get("can_record_result") or get("can_record_failure"):
            candidates.append("trial.result")
        if get("can_complete_retrospective"):
            candidates.append("trial.retrospective.complete")
    elif kind == "settlement" and get("can_complete_zero") and get("batch_id"):
        candidates.append("settlement.billing-request.complete-zero")
    elif kind in {"requirement", "application", "acceptance", "quotation"}:
        for flag, action in (
            ("can_edit", "update"),
            ("can_submit", "submit"),
            ("can_claim", "claim"),
            ("can_withdraw", "withdraw"),
            ("can_unpublish", "unpublish"),
            ("can_create", "create"),
        ):
            if get(flag, capabilities.get(flag, False)):
                candidates.append(kind + "." + action)
        if child and (
            kind == "application" or (kind == "quotation" and get("flow_revision", 1) < 7)
        ):
            candidates = []
        if kind == "quotation" and get("commercial_workflow_version", 2) != 2:
            candidates = []
        elif (
            kind == "quotation"
            and capabilities.get("can_requote")
            and get("source", {}).get("manual_closure_id")
        ):
            candidates.append("quotation.create")
        if (
            kind == "application"
            and get("project_type") == "ORDINARY"
            and get("can_direct_initiate")
        ):
            candidates.append("application.direct-initiate")
            candidates = [
                candidate for candidate in candidates if candidate != "application.submit"
            ]
    from .cli_sensitive import operations as sensitive_operations
    from .cli_writes import WRITE_INPUTS

    enabled = set(WRITE_INPUTS) | {
        spec.command_id for spec in sensitive_operations() if spec.availability == "available"
    }
    candidates = [candidate for candidate in candidates if candidate in enabled]
    if kind == "application" and get("initiation_source"):
        candidates = ["application.unified"] if get("can_edit") else []
        if get("can_withdraw"):
            candidates.append(
                "subproject.application.withdraw" if child else "application.withdraw"
            )
    if isinstance(result, dict):
        return {**result, "effective_actions": candidates}
    result.effective_actions = candidates
    return result
