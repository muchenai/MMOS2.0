"""Phase 5 CLI adapter for Security Audit."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from ninja import Schema
from pydantic import Field

from erp_server.business import StrictSchema
from erp_server.cli_helpers import read_spec, strict_input_from
from erp_server.command_contracts import OperationSpec


class SecurityEventOut(Schema):
    id: int
    actor_id: int | None
    actor_name: str = "姓名未维护"
    target_user_id: int | None
    target_user_name: str = "—"
    action: str
    outcome: str
    request_id: UUID | None
    client_source: str | None = None
    command_id: str | None = None
    grant_id: UUID | None = None
    execution_id: UUID | None = None
    created_at: datetime


class SecurityEventsOut(Schema):
    items: list[SecurityEventOut]
    total: int


class SecurityEventsInput(StrictSchema):
    page: int = Field(default=1, ge=1, le=10000)
    actor: str = Field(default="", max_length=100)
    action: str = Field(default="", max_length=64)
    outcome: str = Field(default="", max_length=64)
    date_from: date | None = None
    date_to: date | None = None


ALL_SPECS: tuple[OperationSpec, ...] = (
    read_spec(
        "audit.security-events",
        "audit:security-events:read",
        SecurityEventsInput,
        SecurityEventsOut,
        "GET /api/v1/audit/security-events",
        domain="audit",
        group="audit",
        title_zh="查询安全审计事件日志",
    ),
)


class AuditExport(Schema):
    csv: str


def cli_operations() -> tuple[OperationSpec, ...]:
    from .api import OperationFilters, OperationPage

    filters = strict_input_from(
        "CliAuditFilters",
        OperationFilters,
        extra_fields={"source": (Literal["AUDIT", "CLI"], "AUDIT")},
        exclude=("batch_key",),
    )
    return (
        *ALL_SPECS,
        read_spec(
            "audit.operations.list",
            "audit:operations:read",
            filters,
            OperationPage,
            "GET /api/v1/audit/operations",
            domain="audit",
            group="audit",
            title_zh="查询业务操作记录",
        ),
        read_spec(
            "audit.operations.export",
            "audit:operations:export",
            filters,
            AuditExport,
            "GET /api/v1/audit/operations/export",
            domain="audit",
            group="audit",
            title_zh="导出脱敏业务操作记录",
        ),
    )


def cli_read(actor, command_id: str, params: dict):
    from . import services

    if command_id in {"audit.operations.list", "audit.operations.export"}:
        from .api import OperationFilters

        filters = OperationFilters.model_validate(params).model_dump()
        if command_id == "audit.operations.export":
            return {"csv": services.operation_page(actor, filters, export=True)}
        return services.operation_page(actor, filters)
    if command_id == "audit.security-events":
        return services.security_event_page(
            actor,
            page=params.get("page", 1),
            actor_search=params.get("actor", ""),
            action=params.get("action", ""),
            outcome=params.get("outcome", ""),
            date_from=params.get("date_from"),
            date_to=params.get("date_to"),
        )
    raise ValueError(f"Unknown audit CLI read command: {command_id}")
