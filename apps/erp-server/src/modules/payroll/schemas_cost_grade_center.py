"""MMOS 2.0 人员成本等级动态变更与配置中心 REST/CLI 契约 DTO（F01/F02/F03/F07/F09）。"""

from __future__ import annotations

from typing import Literal

from ninja import Schema
from pydantic import Field, StrictBool, StrictInt, StrictStr

from erp_server.business import NonEmpty, PositiveId, StrictSchema

# ---------------------------------------------------------------------------
# F01: 成本等级标准版本化查看与维护
# ---------------------------------------------------------------------------


class CostGradeStandardItemOut(Schema):
    label: str
    display_name: str
    is_grade_band: bool
    salary_lower: int | None = None
    salary_upper: int | None = None
    median_value: str | None = None
    median_unit: str
    daily_rate: str | None = None
    hourly_rate: str | None = None
    positioning: str
    persona: str
    standard_effective_month: str
    rate_effective_month: str | None = None
    standard_version: str
    rate_version: str


class CostGradeStandardsOut(Schema):
    month: str
    can_edit_rates: bool
    can_edit_standards: bool
    can_publish_reevaluation: bool
    can_retry_recalculation: bool
    items: list[CostGradeStandardItemOut]


class CostGradeStandardMetadataUpdateIn(StrictSchema):
    month: NonEmpty = Field(max_length=7)
    display_name: NonEmpty = Field(max_length=32)
    median_value: str | None = Field(default=None, max_length=20)
    median_unit: Literal["MONTHLY", "DAILY"] | None = None
    positioning: StrictStr = Field(default="", max_length=128)
    persona: StrictStr = Field(default="", max_length=4000)
    expected_version: NonEmpty = Field(max_length=64)


class CostGradeStandardDraftItemIn(StrictSchema):
    label: NonEmpty = Field(max_length=32)
    display_name: str | None = Field(default=None, max_length=32)
    salary_lower: StrictInt | None = Field(default=None, gt=0)
    salary_upper: StrictInt | None = Field(default=None, gt=0)
    median_value: str | None = Field(default=None, max_length=20)
    median_unit: Literal["MONTHLY", "DAILY"] | None = None
    positioning: StrictStr | None = Field(default=None, max_length=128)
    persona: StrictStr | None = Field(default=None, max_length=4000)


# ---------------------------------------------------------------------------
# F02: 交付部门范围与岗位成本路径映射配置
# ---------------------------------------------------------------------------


class CostGradeDeliveryDeptIn(StrictSchema):
    organization_id: PositiveId
    include_descendants: StrictBool = True


class CostGradeDeliveryDeptOut(Schema):
    organization_id: int
    organization_name: str
    include_descendants: bool


class CostGradePositionMappingIn(StrictSchema):
    position_id: PositiveId
    path_type: Literal["FIXED_MANAGEMENT", "DELIVERY_INTERN", "PROFESSIONAL_BAND"]
    target_label: StrictStr = Field(default="", max_length=32)
    location_mode: Literal["ANY", "ONLINE", "OFFLINE"] = "ANY"
    is_active: StrictBool = True


class CostGradePositionMappingOut(Schema):
    id: int
    position_id: int
    position_code: str
    position_name: str
    department_id: int | None = None
    department_name: str
    path_type: str
    target_label: str
    location_mode: str
    is_active: bool
    effective_month: str
    version: int


class CostGradeMappingsOut(Schema):
    month: str
    can_edit: bool
    scope_effective_month: str | None = None
    scope_version: int
    delivery_departments: list[CostGradeDeliveryDeptOut]
    default_delivery_departments: list[CostGradeDeliveryDeptOut] = Field(default_factory=list)
    expanded_department_ids: list[int]
    mappings: list[CostGradePositionMappingOut]


class CostGradeMappingValidateIn(StrictSchema):
    month: NonEmpty = Field(max_length=7)
    delivery_departments: list[CostGradeDeliveryDeptIn] | None = None
    mappings: list[CostGradePositionMappingIn] | None = None


class CostGradeMappingValidateOut(Schema):
    valid: bool
    month: str
    expanded_department_ids: list[int]


# ---------------------------------------------------------------------------
# F03: 规则/映射改版试算预览与批量重评生效
# ---------------------------------------------------------------------------


class CostGradeReevaluationPreviewIn(StrictSchema):
    target_month: NonEmpty = Field(max_length=7)
    mode: Literal["RULE_CHANGE", "CUTOVER_CALIBRATION"] = "RULE_CHANGE"
    draft_standards: list[CostGradeStandardDraftItemIn] | None = None
    draft_delivery_departments: list[CostGradeDeliveryDeptIn] | None = None
    draft_mappings: list[CostGradePositionMappingIn] | None = None
    overwrite_manual: StrictBool = False
    page: StrictInt = Field(default=1, ge=1)
    limit: StrictInt = Field(default=50, ge=1, le=100)


class CostGradeReevaluationPublishIn(StrictSchema):
    preview_digest: NonEmpty = Field(max_length=64)
    reason: NonEmpty = Field(min_length=5, max_length=200)
    confirm_high_risk: StrictBool


class CostGradeReevaluationItemOut(Schema):
    id: int
    person_id: int
    employee_no: str
    person_name: str
    department_name: str
    position_name: str
    salary_basis: str | None = None
    before_label: str
    before_status: str | None = None
    after_label: str
    after_status: str | None = None
    change_category: str
    specialist_m_nonzero: bool
    has_manual_override: bool
    special_plan_preserved: bool
    location_conflict: bool
    note: str


class CostGradeRecalcStatusBriefOut(Schema):
    change_id: str
    status: str


class CostGradeReevaluationBatchOut(Schema):
    id: int
    target_month: str
    mode: str
    status: str
    preview_digest: str
    overwrite_manual: bool
    reason: str
    total_evaluated: int
    upgraded_count: int
    downgraded_count: int
    added_count: int
    cancelled_count: int
    special_preserved_count: int
    unchanged_count: int
    pending_salary_count: int
    recalculation_ids: list[str]
    recalculation_statuses: list[CostGradeRecalcStatusBriefOut] = Field(default_factory=list)
    previewed_by_name: str | None = None
    published_by_name: str | None = None
    previewed_at: str
    published_at: str | None = None
    items_total: int | None = None
    page: int | None = None
    limit: int | None = None
    items: list[CostGradeReevaluationItemOut] | None = None


class CostGradeReevaluationBatchListOut(Schema):
    total: int
    page: int
    limit: int
    items: list[CostGradeReevaluationBatchOut]


class CostGradeReevaluationBatchQuery(StrictSchema):
    target_month: str | None = Field(default=None, max_length=7)
    status: Literal["PREVIEW", "RUNNING", "COMPLETED", "PARTIAL_FAILED"] | None = None
    page: int = Field(default=1, ge=1)
    limit: int = Field(default=20, ge=1, le=100)


class CostGradeReevaluationDetailQuery(StrictSchema):
    change_category: str | None = Field(default=None, max_length=32)
    include_unchanged: bool = False
    page: int = Field(default=1, ge=1)
    limit: int = Field(default=50, ge=1, le=100)


# ---------------------------------------------------------------------------
# F07: 变更时间轴与专员岗 M!=0 复核台账
# ---------------------------------------------------------------------------


class CostGradeTimelineItemOut(Schema):
    id: int
    effective_month: str
    before_label: str
    before_status: str | None = None
    after_label: str
    after_status: str | None = None
    source_mode: str
    source_mode_label: str
    trigger_ref: str
    actor_name: str
    is_system: bool
    reason: str
    specialist_m_nonzero: bool
    location_conflict: bool
    metadata: dict = Field(default_factory=dict)
    created_at: str


class CostGradeTimelineOut(Schema):
    person_id: int
    employee_no: str
    person_name: str
    total: int
    page: int
    limit: int
    items: list[CostGradeTimelineItemOut]


class CostGradeTimelineQuery(StrictSchema):
    page: int = Field(default=1, ge=1)
    limit: int = Field(default=50, ge=1, le=100)


class SpecialistMNonzeroItemOut(Schema):
    person_id: int
    employee_no: str
    person_name: str
    department_name: str
    position_name: str
    p_amount: str
    p_unit: str
    a_amount: str
    a_unit: str
    m_amount: str
    m_unit: str
    salary_basis: str | None = None
    current_label: str
    effective_month: str
    version_no: int
    version_effective_from: str


class SpecialistMNonzeroReviewOut(Schema):
    month: str
    total: int
    page: int
    limit: int
    items: list[SpecialistMNonzeroItemOut]


class SpecialistMNonzeroQuery(StrictSchema):
    search: str = Field(default="", max_length=64)
    page: int = Field(default=1, ge=1)
    limit: int = Field(default=50, ge=1, le=100)


# ---------------------------------------------------------------------------
# F09: 成本级别异步项目重算任务查询与财务重试
# ---------------------------------------------------------------------------


class CostGradeRecalcTargetOut(Schema):
    project_id: int
    project_name: str
    week_start: str
    report_id: int | None = None
    status: str
    error_code: str


class CostGradeRecalculationRowOut(Schema):
    change_id: str
    status: str
    generation: int
    error_code: str
    affected_project_ids: list[int]
    failed_project_ids: list[int]
    saved_report_count: int
    unsubmitted_week_count: int
    targets: list[CostGradeRecalcTargetOut]
    created_at: str
    updated_at: str


class CostGradeRecalculationsOut(Schema):
    total: int
    page: int
    limit: int
    can_retry: bool
    items: list[CostGradeRecalculationRowOut]


class CostGradeRecalculationsQuery(StrictSchema):
    status: Literal["PENDING", "RUNNING", "SUCCEEDED", "FAILED"] | None = None
    page: int = Field(default=1, ge=1)
    limit: int = Field(default=20, ge=1, le=100)


class CostGradeRecalcRetryOut(Schema):
    change_id: str
    status: str
    generation: int
    error_code: str
