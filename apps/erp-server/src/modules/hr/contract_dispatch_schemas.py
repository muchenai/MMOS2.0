"""MMOS 2.18.0 闭环 B：批量发合同、样例预览、批次台账、外部认领、催签链接与人员解析 DTO。"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from ninja import Schema
from pydantic import Field

from erp_server.business import NonEmpty, StrictSchema


class ContractBatchItemIn(Schema):
    item_key: str = ""
    person_id: int | None = None
    onboarding_id: int | None = None
    renewal_id: int | None = None
    intern_retention_draft_id: int | None = None
    part_time_exception_request_id: int | None = None
    replaces_contract_id: int | None = None
    company_id: int | None = None
    scene: str | None = None
    template_id: int | None = None
    template_switch_reason: str = ""
    field_overrides: dict[str, str] = Field(default_factory=dict)
    skip: bool = False
    skip_reason: str = ""


class ContractBatchPreflightIn(Schema):
    entry_source: str = Field(..., min_length=1, max_length=32)
    selection_mode: str = Field(default="RULE_MATCHED", max_length=24)
    default_template_id: int | None = None
    items: list[ContractBatchItemIn] = Field(default_factory=list)


class ContractBatchFieldMetaOut(Schema):
    var: str
    source: str
    required: bool
    readonly: bool
    personal_unique: bool
    system_value: str
    resolved_value: str
    overridden: bool
    missing: bool
    empty_display: str = ""


class ContractBatchPreflightItemOut(Schema):
    item_key: str
    person_id: int | None = None
    employee_no: str = ""
    person_name: str = ""
    onboarding_id: int | None = None
    renewal_id: int | None = None
    intern_retention_draft_id: int | None = None
    part_time_exception_request_id: int | None = None
    replaces_contract_id: int | None = None
    scene: str
    company_id: int | None = None
    company_name: str = ""
    signing_entity_config_id: int | None = None
    employment_type: str = ""
    department_name: str = ""
    position_name: str = ""
    matched_rule_id: int | None = None
    matched_rule_name: str = ""
    template_id: int | None = None
    template_code: str = ""
    template_name: str = ""
    contract_type: str = ""
    template_version_id: int | None = None
    template_version_no: int | None = None
    template_switched: bool = False
    template_switch_reason: str = ""
    skip: bool = False
    skip_reason: str = ""
    blocked: bool = False
    blockers: list[str] = Field(default_factory=list)
    missing_fields: list[str] = Field(default_factory=list)
    system_fields: dict[str, str] = Field(default_factory=dict)
    field_overrides: dict[str, str] = Field(default_factory=dict)
    resolved_fields: dict[str, str] = Field(default_factory=dict)
    field_metas: list[ContractBatchFieldMetaOut] = Field(default_factory=list)


class ContractBatchPreflightOut(Schema):
    entry_source: str
    selection_mode: str
    default_template_id: int | None = None
    total_count: int
    sendable_count: int
    blocked_count: int
    skipped_count: int
    preflight_fingerprint: str
    all_variables: list[str] = Field(default_factory=list)
    editable_variables: list[str] = Field(default_factory=list)
    readonly_variables: list[str] = Field(default_factory=list)
    personal_unique_variables: list[str] = Field(default_factory=list)
    items: list[ContractBatchPreflightItemOut] = Field(default_factory=list)


class ContractBatchPreviewPdfIn(Schema):
    entry_source: str = Field(..., min_length=1, max_length=32)
    selection_mode: str = Field(default="RULE_MATCHED", max_length=24)
    default_template_id: int | None = None
    items: list[ContractBatchItemIn] = Field(default_factory=list)
    sample_item_key: str | None = None
    sample_person_id: int | None = None
    skip_blocked: bool = False


class ContractBatchDispatchIn(Schema):
    idempotency_key: str = Field(..., min_length=1, max_length=128)
    preview_fingerprint: str = Field(..., min_length=1, max_length=64)
    entry_source: str = Field(..., min_length=1, max_length=32)
    selection_mode: str = Field(default="RULE_MATCHED", max_length=24)
    default_template_id: int | None = None
    sample_person_id: int | None = None
    skip_blocked: bool = False
    items: list[ContractBatchItemIn] = Field(default_factory=list)


class ContractDispatchBatchItemOut(Schema):
    id: int
    person_id: int | None = None
    employee_no: str = ""
    person_name: str = ""
    onboarding_id: int | None = None
    renewal_id: int | None = None
    intern_retention_draft_id: int | None = None
    part_time_exception_request_id: int | None = None
    replaces_contract_id: int | None = None
    scene: str
    company_id: int | None = None
    company_name: str = ""
    template_id: int | None = None
    template_name: str = ""
    template_version_id: int | None = None
    template_version_no: int | None = None
    contract_id: int | None = None
    contract_state: str = ""
    task_id: str = ""
    item_status: str
    error_code: str = ""
    error_message: str = ""
    template_switch_reason: str = ""
    can_get_signing_url: bool = False
    can_cancel_signing: bool = False
    can_retry: bool = False
    can_rollback_source: bool = False
    created_at: datetime
    updated_at: datetime


class ContractDispatchBatchSummaryOut(Schema):
    id: int
    idempotency_key: str
    entry_source: str
    selection_mode: str
    default_template_id: int | None = None
    default_template_name: str = ""
    sample_person_id: int | None = None
    preview_fingerprint: str = ""
    confirmed_scope_summary: dict[str, Any] = Field(default_factory=dict)
    total_count: int
    queued_count: int
    dispatched_count: int
    failed_count: int
    needs_review_count: int
    skipped_count: int
    signed_count: int = 0
    created_by_name: str = "—"
    created_at: datetime
    updated_at: datetime


class ContractDispatchBatchListOut(Schema):
    total: int
    offset: int
    limit: int
    items: list[ContractDispatchBatchSummaryOut]


class ContractDispatchBatchDetailOut(ContractDispatchBatchSummaryOut):
    items: list[ContractDispatchBatchItemOut] = Field(default_factory=list)


class ExternalFadadaClaimIn(Schema):
    person_id: int
    sign_task_id: str = Field(..., min_length=1, max_length=128)
    reason: str = Field(..., min_length=1, max_length=500)
    onboarding_id: int | None = None
    renewal_id: int | None = None
    company_id: int | None = None
    contract_type: str = ""
    starts_on: date | None = None
    ends_on: date | None = None


class ExternalFadadaClaimOut(Schema):
    contract_id: int
    person_id: int
    sign_task_id: str
    company_id: int
    state: str
    archived: bool
    render_mode: str


class ContractSigningUrlOut(Schema):
    contract_id: int
    task_id: str
    signing_url: str


class ContractSigningCancelIn(StrictSchema):
    reason: NonEmpty = Field(..., max_length=500)


class ContractSigningCancelOut(Schema):
    contract_id: int
    task_id: str
    state: str
    provider_status: str
    already_revoked_remotely: bool = False


class ContractBatchTemplateOptionOut(Schema):
    id: int
    code: str
    name: str
    contract_type: str
    current_version_id: int
    current_version_no: int
    enable_cross_page_seal: bool = False
    allow_manual_select: bool = True


class ContractBatchTemplateOptionsOut(Schema):
    total: int
    items: list[ContractBatchTemplateOptionOut] = Field(default_factory=list)


class ResolveBatchPeopleIn(Schema):
    query: str = ""
    raw_lines: list[str] = Field(default_factory=list)
    limit: int = Field(default=50, ge=1, le=200)
    page: int = Field(default=1, ge=1)
    page_size: int | None = Field(default=None, ge=1, le=100)


class ResolvedBatchPersonOut(Schema):
    person_id: int
    employee_no: str = ""
    name: str
    company_id: int | None = None
    company_name: str = ""
    department_name: str = ""
    position_name: str = ""
    employment_type: str = ""
    employment_status: str = ""


class AmbiguousBatchPersonOut(Schema):
    token: str
    candidates: list[ResolvedBatchPersonOut] = Field(default_factory=list)


class ResolveBatchPeopleOut(Schema):
    matched: list[ResolvedBatchPersonOut] = Field(default_factory=list)
    ambiguous: list[AmbiguousBatchPersonOut] = Field(default_factory=list)
    unmatched: list[str] = Field(default_factory=list)
    duplicate_count: int = 0
    total: int = 0
    page: int = 1
    page_size: int = 50
