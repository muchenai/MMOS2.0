"""Explicit domain-owned DTOs for delegated read commands."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from ninja import Schema
from pydantic import Field

from erp_server.business import PositiveId, StrictSchema
from erp_server.command_contracts import OperationSpec


class ProjectListInput(StrictSchema):
    search: Annotated[str, Field(max_length=200)] = ""
    offset: Annotated[int, Field(ge=0, le=100000)] = 0
    limit: Annotated[int, Field(ge=1, le=100)] = 50


class ProjectGetInput(StrictSchema):
    id: PositiveId


class QuotationContextInput(StrictSchema):
    project_id: PositiveId


class CliParent(Schema):
    project_id: int
    project_code: str
    project_name: str


class CliProjectOut(Schema):
    project_id: int
    project_code: str
    project_name: str
    project_type: Literal["ORDINARY", "SUBPROJECT"]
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
    project_type: Literal["ORDINARY", "SUBPROJECT"]
    project_id: int
    project_code: str
    project_name: str
    requirement_id: int | None
    initiation_id: int | None
    trial_id: int | None


class CliQuote(Schema):
    quote_id: int
    project_type: Literal["ORDINARY", "SUBPROJECT"]
    source_type: Literal["ORDINARY", "SUBPROJECT"]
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


def cli_operations():
    return (
        OperationSpec(
            "project.list",
            ("project", "list"),
            "project:read",
            ProjectListInput,
            CliProjectPage,
            "GET /api/v1/annotation-projects/projects",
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


def cli_read(actor, command_id, params):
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
