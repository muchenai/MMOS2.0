"""MMOS 2.18.0 闭环 A（合同模板库、发送规则、签约主体电子签配置）Pydantic/Ninja Schemas。"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from ninja import Schema
from pydantic import Field

from erp_server.business import NonEmpty, PositiveId, StrictSchema

# ---------------------------------------------------------------------------
# 1. 白名单变量目录
# ---------------------------------------------------------------------------


class ContractVariableGroupOut(Schema):
    key: str
    label: str


class ContractVariableItemOut(Schema):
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


class DeprecatedVariableOut(Schema):
    name: str
    message: str


class ContractVariableCatalogOut(Schema):
    groups: list[ContractVariableGroupOut]
    items: list[ContractVariableItemOut]
    default_sign_anchors: dict[str, dict[str, Any]]
    deprecated_variables: list[DeprecatedVariableOut]


# ---------------------------------------------------------------------------
# 2. 合同模板与不可变版本
# ---------------------------------------------------------------------------


class ContractTemplateVersionOut(Schema):
    id: int
    template_id: int
    version_no: int
    source_file_path: str
    file_name: str
    file_sha256: str
    declared_variables: list[str]
    field_mappings: list[dict[str, Any]]
    detected_anchors: dict[str, int]
    sign_anchors_snapshot: dict[str, Any]
    enable_cross_page_seal_snapshot: bool
    cross_page_seal_config_snapshot: dict[str, Any]
    default_term_config_snapshot: dict[str, Any]
    inspection_ok: bool
    inspection_errors: list[str]
    change_note: str
    created_by_id: int | None
    created_by_name: str
    created_at: datetime


class ContractTemplateItemOut(Schema):
    id: int
    code: str
    name: str
    contract_type: str
    status: str
    current_version_id: int | None
    current_version_no: int | None
    signing_order: str
    enable_cross_page_seal: bool
    cross_page_seal_config: dict[str, Any]
    sign_anchors: dict[str, Any]
    default_term_config: dict[str, Any]
    allow_manual_select: bool
    active_rule_count: int
    total_rule_count: int
    version_count: int
    can_delete: bool = False
    updated_by_name: str
    created_at: datetime
    updated_at: datetime


class ContractTemplatePageOut(Schema):
    total: int
    page: int
    page_size: int
    items: list[ContractTemplateItemOut]
    contract_types: list[str]


class ContractTemplateDetailOut(ContractTemplateItemOut):
    current_version: ContractTemplateVersionOut | None
    versions: list[ContractTemplateVersionOut]


class ContractTemplateDeleteIn(StrictSchema):
    reason: NonEmpty = Field(..., max_length=500)


class ContractTemplateDeleteOut(Schema):
    deleted: bool = True
    template_id: int
    code: str
    name: str


class ContractTemplateUpdateIn(StrictSchema):
    name: NonEmpty | None = None
    contract_type: NonEmpty | None = None
    status: Literal["DRAFT", "PUBLISHED", "DISABLED"] | None = None
    signing_order: Literal["EMPLOYEE_FIRST", "COMPANY_FIRST"] | None = None
    enable_cross_page_seal: bool | None = None
    cross_page_seal_config: dict[str, Any] | None = None
    sign_anchors: dict[str, Any] | None = None
    default_term_config: dict[str, Any] | None = None
    field_mappings: list[dict[str, Any]] | None = None
    allow_manual_select: bool | None = None
    current_version_id: PositiveId | None = None
    change_note: str = ""


class ContractTemplatePreviewIn(StrictSchema):
    person_id: PositiveId | None = None
    field_overrides: dict[str, str] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# 3. 合同发送规则与模拟匹配
# ---------------------------------------------------------------------------


class ContractDispatchRuleShadowWarningOut(Schema):
    shadowed_rule_id: int
    shadowed_rule_name: str
    shadowed_priority: int
    by_rule_id: int
    by_rule_name: str
    by_priority: int
    message: str


class ContractDispatchRuleOut(Schema):
    id: int
    name: str
    scene: str
    trigger_mode: str
    priority: int
    is_enabled: bool
    template_id: int
    template_code: str
    template_name: str
    template_status: str
    template_current_version_no: int | None
    template_ids_reserved: list[int]
    company_ids: list[int]
    company_names: list[str]
    employment_types: list[str]
    department_ids: list[int]
    department_names: list[str]
    position_ids: list[int]
    position_names: list[str]
    position_keywords: list[str]
    pay_unit: str
    salary_min: str | None
    salary_max: str | None
    condition_fingerprint: str
    condition_summary: str
    shadow_warnings: list[ContractDispatchRuleShadowWarningOut]
    updated_by_name: str
    created_at: datetime
    updated_at: datetime


class ContractOptionItemOut(Schema):
    id: int
    name: str
    code: str = ""
    extra: str = ""


class ContractDispatchRuleListOut(Schema):
    total: int
    items: list[ContractDispatchRuleOut]
    shadow_warnings: list[ContractDispatchRuleShadowWarningOut]
    company_options: list[ContractOptionItemOut]
    department_options: list[ContractOptionItemOut]
    position_options: list[ContractOptionItemOut]
    template_options: list[ContractOptionItemOut]
    employment_type_options: list[dict[str, str]]


class ContractDispatchRuleCreateIn(StrictSchema):
    name: NonEmpty
    scene: Literal["ONBOARDING", "RENEWAL", "CONVERSION"]
    trigger_mode: Literal["MANUAL_CONFIRM", "AUTO_DISPATCH"] = "MANUAL_CONFIRM"
    priority: int = Field(default=100, ge=1, le=999999)
    is_enabled: bool = False
    template_id: PositiveId
    company_ids: list[PositiveId] = Field(default_factory=list)
    employment_types: list[str] = Field(default_factory=list)
    department_ids: list[PositiveId] = Field(default_factory=list)
    position_ids: list[PositiveId] = Field(default_factory=list)
    position_keywords: list[str] = Field(default_factory=list)
    pay_unit: Literal["", "MONTHLY", "DAILY", "HOURLY"] = ""
    salary_min: Decimal | None = None
    salary_max: Decimal | None = None


class ContractDispatchRuleUpdateIn(StrictSchema):
    name: NonEmpty | None = None
    scene: Literal["ONBOARDING", "RENEWAL", "CONVERSION"] | None = None
    trigger_mode: Literal["MANUAL_CONFIRM", "AUTO_DISPATCH"] | None = None
    priority: int | None = Field(default=None, ge=1, le=999999)
    is_enabled: bool | None = None
    template_id: PositiveId | None = None
    company_ids: list[PositiveId] | None = None
    employment_types: list[str] | None = None
    department_ids: list[PositiveId] | None = None
    position_ids: list[PositiveId] | None = None
    position_keywords: list[str] | None = None
    pay_unit: Literal["", "MONTHLY", "DAILY", "HOURLY"] | None = None
    salary_min: Decimal | None = None
    salary_max: Decimal | None = None
    clear_salary_min: bool = False
    clear_salary_max: bool = False


class ContractDispatchRuleToggleIn(StrictSchema):
    is_enabled: bool
    reason: str = ""


class ContractDispatchRuleSimulateIn(StrictSchema):
    scene: Literal["ONBOARDING", "RENEWAL", "CONVERSION"]
    person_id: PositiveId | None = None
    company_id: PositiveId | None = None
    employment_type: str = ""
    department_id: PositiveId | None = None
    position_id: PositiveId | None = None
    position_name: str = ""
    pay_unit: Literal["", "MONTHLY", "DAILY", "HOURLY"] = ""
    salary_amount: Decimal | None = None


class ContractDispatchRuleSimulateCandidateOut(Schema):
    rule_id: int
    rule_name: str
    priority: int
    trigger_mode: str
    template_id: int
    template_name: str
    template_version_no: int | None
    matched: bool
    selected: bool
    reasons: list[str]


class ContractDispatchRuleSimulateOut(Schema):
    scene: str
    status: Literal["MATCHED", "UNMATCHED"]
    matched: bool
    input_summary: dict[str, Any]
    matched_rule_id: int | None
    matched_rule_name: str | None
    trigger_mode: str | None
    locked_template_id: int | None
    locked_template_code: str | None
    locked_template_name: str | None
    locked_template_version_id: int | None
    locked_template_version_no: int | None
    candidates: list[ContractDispatchRuleSimulateCandidateOut]
    shadow_warnings: list[ContractDispatchRuleShadowWarningOut]


# ---------------------------------------------------------------------------
# 4. 签约主体电子签配置
# ---------------------------------------------------------------------------


class ContractSigningEntityOut(Schema):
    id: int
    company_id: int
    company_name: str
    company_code: str
    fadada_corp_open_id: str
    default_seal_id: str
    cross_page_seal_id: str
    silent_sign_enabled: bool
    legal_representative: str
    registered_address: str
    contact_phone: str
    last_verified_at: datetime | None
    last_verify_result: dict[str, Any]
    is_enabled: bool
    dispatch_ready: bool
    updated_by_name: str
    created_at: datetime
    updated_at: datetime


class ContractSigningEntityListOut(Schema):
    total: int
    items: list[ContractSigningEntityOut]
    company_options: list[ContractOptionItemOut]


class ContractSigningEntityCreateIn(StrictSchema):
    company_id: PositiveId
    fadada_corp_open_id: NonEmpty
    default_seal_id: NonEmpty
    cross_page_seal_id: str = ""
    silent_sign_enabled: bool = False
    legal_representative: str = ""
    registered_address: str = ""
    contact_phone: str = ""
    is_enabled: bool = False


class ContractSigningEntityUpdateIn(StrictSchema):
    fadada_corp_open_id: NonEmpty | None = None
    default_seal_id: NonEmpty | None = None
    cross_page_seal_id: str | None = None
    silent_sign_enabled: bool | None = None
    legal_representative: str | None = None
    registered_address: str | None = None
    contact_phone: str | None = None
    is_enabled: bool | None = None


class ContractSigningEntityVerifyOut(Schema):
    entity: ContractSigningEntityOut
    ok: bool
    code: str
    message: str
    steps: list[dict[str, Any]]
