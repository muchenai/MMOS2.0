"""Public approval inputs and routing DTOs for other modules."""

from dataclasses import dataclass, field
from datetime import date, datetime

from .quotation_policy_schemas import QuotationDecisionOut
from .routing_schemas import RoutingAssignmentOut

__all__ = ["NormalizedApproval", "RoutingAssignmentOut", "QuotationDecisionOut"]


@dataclass(frozen=True)
class NormalizedApproval:
    instance_code: str
    approval_type: str
    status: str
    employee_no: str
    tenant_key: str = ""
    definition_code: str = ""
    effective_date: date | None = None
    organization_code: str | None = None
    position_code: str | None = None
    occurred_at: datetime | None = None
    payload: dict = field(default_factory=dict)
