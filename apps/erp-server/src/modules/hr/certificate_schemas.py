"""MMOS 2.18.0 闭环 D（证明模板库、预盖章底板、5 步批量发证明、飞书单聊投递与学校原件）Schemas。"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from ninja import Schema
from pydantic import Field

from erp_server.business import NonEmpty, PositiveId, StrictSchema

# ---------------------------------------------------------------------------
# 1. 预盖章公司底板
# ---------------------------------------------------------------------------


class CertificateBaseplateOut(Schema):
    id: int
    code: str
    name: str
    company_id: int
    company_name: str
    file_name: str
    file_sha256: str
    file_type: str
    status: str
    approved_by_name: str
    approved_at: datetime | None
    created_by_name: str
    created_at: datetime
    updated_at: datetime


class CertificateCompanyOptionOut(Schema):
    id: int
    name: str
    code: str = ""


class CertificateBaseplateListOut(Schema):
    total: int
    items: list[CertificateBaseplateOut]
    company_options: list[CertificateCompanyOptionOut] = Field(default_factory=list)


class CertificateBaseplateStatusUpdateIn(StrictSchema):
    status: Literal["APPROVED", "DISABLED"]
    reason: str = ""


# ---------------------------------------------------------------------------
# 2. 证明模板库与变量目录
# ---------------------------------------------------------------------------


class CertificateVariableGroupOut(Schema):
    key: str
    label: str


class CertificateVariableItemOut(Schema):
    name: str
    placeholder: str
    group: str
    group_label: str
    source_type: str
    resolver_key: str
    description: str
    format_rule: str
    mock_value: str
    default_required: bool
    default_empty_display: str


class CertificateVariableCatalogOut(Schema):
    groups: list[CertificateVariableGroupOut]
    items: list[CertificateVariableItemOut]
    default_certificate_types: list[str]


class CertificateTemplateVersionOut(Schema):
    id: int
    template_id: int
    version_no: int
    baseplate_id: int | None
    baseplate_name: str
    file_name: str
    file_sha256: str
    declared_variables: list[str]
    field_mappings: list[dict[str, Any]]
    inspection_ok: bool
    inspection_errors: list[str]
    inspection_warnings: list[str]
    change_note: str
    created_by_name: str
    created_at: datetime


class CertificateTemplateOut(Schema):
    id: int
    code: str
    name: str
    company_id: int
    company_name: str
    certificate_type: str
    baseplate_id: int | None
    baseplate_name: str
    baseplate_status: str
    status: str
    current_version_id: int | None
    current_version_no: int | None
    allow_manual_select: bool
    version_count: int
    can_delete: bool = False
    updated_by_name: str
    created_at: datetime
    updated_at: datetime


class CertificateTemplateListOut(Schema):
    total: int
    offset: int
    limit: int
    items: list[CertificateTemplateOut]


class CertificateTemplateDetailOut(Schema):
    template: CertificateTemplateOut
    versions: list[CertificateTemplateVersionOut]


class CertificateTemplateDeleteIn(StrictSchema):
    reason: NonEmpty = Field(..., max_length=500)


class CertificateTemplateDeleteOut(Schema):
    deleted: bool = True
    template_id: int
    code: str
    name: str


class CertificateDispatchTemplateOptionOut(Schema):
    id: int
    code: str
    name: str
    company_id: int
    company_name: str
    certificate_type: str
    baseplate_id: int | None
    baseplate_name: str
    current_version_id: int | None
    current_version_no: int | None
    declared_variables: list[str]
    field_mappings: list[dict[str, Any]]


class CertificateDispatchTemplateOptionsOut(Schema):
    total: int
    items: list[CertificateDispatchTemplateOptionOut]


class CertificateTemplateUpdateIn(StrictSchema):
    name: NonEmpty | None = None
    certificate_type: NonEmpty | None = None
    baseplate_id: PositiveId | None = None
    status: Literal["DRAFT", "PUBLISHED", "DISABLED"] | None = None
    allow_manual_select: bool | None = None
    current_version_id: PositiveId | None = None
    field_mappings: list[dict[str, Any]] | None = None
    change_note: str = ""


class CertificateTemplatePreviewIn(StrictSchema):
    field_overrides: dict[str, str] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# 3. 证明申请登记
# ---------------------------------------------------------------------------


class CertificateApplicationOut(Schema):
    id: int
    person_id: int
    person_name: str
    employee_no: str
    certificate_type: str
    application_no: str
    source_channel: str
    approval_status: str
    evidence_note: str
    applicable_period_start: date | None
    applicable_period_end: date | None
    is_approval_readonly: bool
    application_fields: dict[str, Any]
    created_by_name: str
    created_at: datetime


class CertificateApplicationListOut(Schema):
    total: int
    offset: int
    limit: int
    items: list[CertificateApplicationOut]


class CertificateApplicationCreateIn(StrictSchema):
    person_id: PositiveId
    certificate_type: NonEmpty
    source_channel: Literal["APPROVAL_SYNC", "HR_MANUAL_EVIDENCE", "RESIGNATION_AUTO"] = (
        "HR_MANUAL_EVIDENCE"
    )
    approval_status: Literal["PENDING", "APPROVED", "REJECTED"] = "APPROVED"
    application_no: str = ""
    evidence_note: str = ""
    applicable_period_start: date | None = None
    applicable_period_end: date | None = None
    application_fields: dict[str, str] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# 4. 5 步批量发证明 & 投递记录
# ---------------------------------------------------------------------------


class CertificateBatchItemIn(StrictSchema):
    item_key: str = ""
    person_id: PositiveId
    application_id: PositiveId | None = None
    manual_application_no: str = ""
    manual_evidence_note: str = ""
    issue_date: date | None = None
    field_overrides: dict[str, str] = Field(default_factory=dict)
    skip: bool = False
    skip_reason: str = ""


class CertificateBatchPreflightIn(StrictSchema):
    template_id: PositiveId
    items: list[CertificateBatchItemIn] = Field(min_length=1, max_length=100)


class CertificateBatchFieldMetaOut(Schema):
    var: str
    source: str
    required: bool
    readonly: bool
    personal_unique: bool
    format: str


class CertificateCandidateApplicationOut(Schema):
    id: int
    application_no: str
    source_channel: str
    approval_status: str = "APPROVED"
    is_approval_readonly: bool = False
    evidence_note: str
    created_at: datetime


class CertificateBatchPreflightItemOut(Schema):
    item_key: str
    person_id: int
    employee_no: str
    person_name: str
    department_name: str
    position_name: str
    company_id: int | None
    company_name: str
    source_contract_id: int | None
    baseplate_id: int
    baseplate_name: str
    issue_date: date
    application_id: int | None
    application_no: str
    manual_application_no: str
    manual_evidence_note: str
    candidate_applications: list[CertificateCandidateApplicationOut]
    recipient_ok: bool
    recipient_error_code: str
    recipient_error_message: str
    recipient_app_id: str
    recipient_receive_id_type: str
    recipient_receive_id_masked: str
    recipient_receive_id_hash: str
    skip: bool
    skip_reason: str
    blocked: bool
    blockers: list[str]
    missing_fields: list[str]
    system_fields: dict[str, str]
    field_overrides: dict[str, str]
    resolved_fields: dict[str, str]
    field_metas: list[CertificateBatchFieldMetaOut]


class CertificateBatchPreflightOut(Schema):
    template_id: int
    template_name: str
    template_version_id: int
    template_version_no: int
    certificate_type: str
    company_id: int
    company_name: str
    baseplate_id: int
    baseplate_name: str
    delivery_channel: str
    total_count: int
    sendable_count: int
    blocked_count: int
    skipped_count: int
    preflight_fingerprint: str
    all_variables: list[str]
    editable_variables: list[str]
    readonly_variables: list[str]
    personal_unique_variables: list[str]
    items: list[CertificateBatchPreflightItemOut]


class CertificateBatchPreviewPdfIn(StrictSchema):
    template_id: PositiveId
    items: list[CertificateBatchItemIn] = Field(min_length=1, max_length=100)
    skip_blocked: bool = False
    sample_item_key: str = ""
    sample_person_id: PositiveId | None = None


class CertificateBatchDispatchIn(StrictSchema):
    template_id: PositiveId
    idempotency_key: NonEmpty
    preview_fingerprint: NonEmpty
    preview_token: str = ""
    sample_person_id: PositiveId | None = None
    skip_blocked: bool = False
    items: list[CertificateBatchItemIn] = Field(min_length=1, max_length=100)


class CertificateDeliveryAttemptOut(Schema):
    id: int
    record_id: int
    attempt_no: int
    retry_of_attempt_id: int | None
    recipient_person_id: int
    verified_feishu_app_id: str
    verified_receive_id_type: str
    verified_receive_id_masked: str
    pdf_sha256: str
    delivery_key: str
    feishu_file_key: str
    feishu_text_message_id: str
    feishu_message_id: str
    status: str
    error_code: str
    error_message: str
    sent_at: datetime | None
    created_by_name: str
    created_at: datetime


class CertificateRecordOut(Schema):
    id: int
    batch_id: int | None
    person_id: int
    person_name: str
    employee_no: str
    application_id: int | None
    application_no: str
    application_source: str
    certificate_type: str
    company_id: int | None
    company_name: str
    source_contract_id: int | None
    template_id: int | None
    template_name: str
    template_version_id: int | None
    template_version_no: int | None
    baseplate_id: int | None
    baseplate_name: str
    issue_date: date | None
    has_pdf: bool
    pdf_sha256: str
    delivery_channel: str
    status: str
    skip_or_block_reason: str
    latest_message_id: str
    latest_sent_at: datetime | None
    verified_receive_id_masked: str
    latest_error_code: str
    latest_error_message: str
    attempt_count: int
    can_retry: bool
    can_reverify: bool = False
    can_query_delivery: bool
    created_by_name: str
    created_at: datetime
    updated_at: datetime
    attempts: list[CertificateDeliveryAttemptOut] = Field(default_factory=list)


class CertificateBatchDetailOut(Schema):
    id: int
    idempotency_key: str
    template_id: int
    template_name: str
    template_version_id: int
    template_version_no: int
    certificate_type: str
    sample_person_id: int | None
    preview_fingerprint: str
    confirmed_scope_summary: dict[str, Any]
    total_count: int
    queued_count: int
    sent_count: int
    failed_count: int
    result_pending_count: int
    needs_review_count: int
    skipped_count: int
    created_by_name: str
    created_at: datetime
    records: list[CertificateRecordOut]


class CertificateRecordListOut(Schema):
    total: int
    offset: int
    limit: int
    can_issue: bool
    items: list[CertificateRecordOut]


class CertificateDeliveryQueryIn(StrictSchema):
    resolved_status: Literal["SENT", "FAILED"] | None = None
    confirmed_message_id: str = ""
    note: str = ""


class ResignationCertificateTriggerIn(StrictSchema):
    person_id: PositiveId
    resignation_id: PositiveId | None = None
    personnel_change_id: PositiveId | None = None


class ResignationCertificateTriggerOut(Schema):
    triggered: bool
    deduplicated: bool
    reason: str
    record_id: int | None
    status: str


# ---------------------------------------------------------------------------
# 5. 学校三类原件归档与盖章记录
# ---------------------------------------------------------------------------


class SchoolDocumentOut(Schema):
    id: int
    person_id: int
    person_name: str
    employee_no: str
    doc_type: str
    doc_type_label: str
    internship_period_start: date | None
    internship_period_end: date | None
    source_contract_id: int | None
    company_id: int | None
    company_name: str
    company_resolution_note: str
    original_file_name: str
    original_file_sha256: str
    seal_requested: bool
    seal_status: str
    seal_approval_ref: str
    has_final_file: bool
    final_file_name: str
    remark: str
    uploaded_by_name: str
    created_at: datetime
    updated_at: datetime


class SchoolDocumentListOut(Schema):
    total: int
    offset: int
    limit: int
    can_manage: bool
    items: list[SchoolDocumentOut]
    company_options: list[CertificateCompanyOptionOut] = Field(default_factory=list)
