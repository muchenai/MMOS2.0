from datetime import datetime
from typing import Literal

from ninja import Schema
from pydantic import Field

from erp_server.business import StrictSchema

from .routing_schemas import RoutingCandidate, RoutingDepartment, RoutingOption, RoutingSources

QuotationPolicyKind = Literal["ORDINARY_QUOTATION", "SUBPROJECT_INITIAL", "QUOTATION_AMENDMENT"]
QuotationPolicyMode = Literal["REQUIRED", "AUTHORIZED_BYPASS"]


class QuotationDecisionOut(StrictSchema):
    kind: QuotationPolicyKind
    mode: QuotationPolicyMode
    policy_version_id: int | None
    direct: bool
    blocked_reason: str = ""


class QuotationPolicyInput(RoutingSources):
    mode: QuotationPolicyMode


class QuotationPolicySave(QuotationPolicyInput):
    preview_token: str = Field(min_length=1)


class QuotationPolicyHistory(Schema):
    version: int
    mode: QuotationPolicyMode
    reason: str
    actor_id: int
    actor_name: str = ""
    created_at: datetime


class QuotationPolicyOut(Schema):
    kind: QuotationPolicyKind
    configured: bool
    mode: QuotationPolicyMode
    version: int
    person_ids: list[int]
    departments: list[RoutingDepartment]
    department_labels: list[RoutingOption]
    candidates: list[RoutingCandidate]
    history: list[QuotationPolicyHistory]


class QuotationPolicyPage(Schema):
    items: list[QuotationPolicyOut]
