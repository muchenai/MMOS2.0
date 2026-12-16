"""MMOS 2.16.0 薪资体系一期 · 闭环二（补贴资格台账与稳岗累计出勤引擎）API / CLI Schema。"""

from __future__ import annotations

from typing import Literal

from ninja import Schema
from pydantic import Field

from erp_server.business import NonEmpty, PositiveId, StrictSchema

MONTH_PATTERN = r"^[0-9]{4}-[0-9]{2}$"
DATE_PATTERN = r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$"


# ---------------------------------------------------------------------------
# Queries & Overview
# ---------------------------------------------------------------------------


class SubsidyMonthQuery(StrictSchema):
    month: str = Field(pattern=MONTH_PATTERN)


class SubsidyPolicyOut(Schema):
    policy_key: str
    policy_label: str
    monthly_amount: str
    threshold_days: str | None = None
    valid_until_month: str | None = None
    effective_from_month: str | None = None
    note: str = ""
    version: int
    updated_by_name: str | None = None
    updated_at: str


class SubsidyPolicyChangeOut(Schema):
    id: int
    policy_key: str
    policy_label: str
    before_snapshot: dict
    after_snapshot: dict
    reason: str = ""
    actor_name: str | None = None
    created_at: str


class SubsidyPoliciesOut(Schema):
    items: list[SubsidyPolicyOut]
    changes: list[SubsidyPolicyChangeOut]


class SubsidyPolicyUpdateIn(StrictSchema):
    policy_key: Literal["INTERNSHIP_SUBSIDY", "COMMUTE_SUBSIDY", "RETENTION_SUBSIDY"]
    monthly_amount: str = Field(max_length=24)
    threshold_days: str | None = Field(default=None, max_length=16)
    valid_until_month: str | None = Field(default=None, pattern=MONTH_PATTERN)
    effective_from_month: str | None = Field(default=None, pattern=MONTH_PATTERN)
    reason: NonEmpty = Field(max_length=500)
    expected_version: int = Field(ge=1)


class SubsidyOverviewOut(Schema):
    month: str
    configured_approval_codes: list[str]
    special_active_count: int
    special_active_amount: str
    special_excluded_count: int
    special_unmatched_count: int
    referral_count: int
    referral_amount: str
    internship_active_count: int
    internship_monthly_standard: str
    internship_valid_until_month: str | None = None
    commute_eligible_count: int
    commute_monthly_standard: str
    open_anomaly_count: int
    retention_accumulating_count: int
    retention_qualified_pending_count: int
    retention_active_for_month_count: int
    retention_threshold_days: str
    retention_monthly_standard: str
    training_payable_count: int
    training_payable_amount: str
    can_manage: bool


# ---------------------------------------------------------------------------
# 5.1 Special Subsidy (AK)
# ---------------------------------------------------------------------------


class SpecialSubsidyQuery(StrictSchema):
    month: str | None = Field(default=None, pattern=MONTH_PATTERN)
    status: str = Field(default="", max_length=32)
    subsidy_kind: str = Field(default="", max_length=24)
    keyword: str = Field(default="", max_length=100)


class SpecialSubsidySyncIn(StrictSchema):
    start_date: str | None = Field(default=None, pattern=DATE_PATTERN)
    end_date: str | None = Field(default=None, pattern=DATE_PATTERN)
    month: str | None = Field(default=None, pattern=MONTH_PATTERN)


class SpecialSubsidyMonthlyCheckIn(StrictSchema):
    month: str = Field(pattern=MONTH_PATTERN)
    eligible_to_receive: bool
    note: str = Field(default="", max_length=500)


class SpecialSubsidyRecordOut(Schema):
    id: int
    approval_code: str
    instance_code: str
    serial_number: str
    detail_index: int
    beneficiary_index: int
    feishu_status: str
    feishu_status_label: str
    application_type: str
    subsidy_kind: str
    subsidy_kind_label: str
    person_id: int | None = None
    employee_no: str
    person_name: str
    employment_status: str
    employment_status_label: str
    beneficiary_open_id: str
    amount: str
    first_payout_month: str | None = None
    last_payout_month: str | None = None
    reason: str
    remark: str
    attachments: list[dict]
    status: str
    status_label: str
    status_note: str
    month_eligible_to_receive: bool | None = None
    month_check_note: str = ""
    month_checked_by: str | None = None
    approved_at: str | None = None
    synced_at: str


class SpecialSubsidyListOut(Schema):
    month: str | None = None
    configured_approval_codes: list[str]
    total_count: int
    active_count: int
    active_amount: str
    excluded_count: int
    unmatched_count: int
    items: list[SpecialSubsidyRecordOut]


class SpecialSubsidySyncOut(Schema):
    start_date: str
    end_date: str
    approval_codes: list[str]
    fetched_instances: int
    synced_rows: int
    excluded_discontinued_rows: int
    reverted_rows: int
    unmatched_rows: int
    audit_log_id: int


# ---------------------------------------------------------------------------
# 5.1 Referral Bonus (Independent Sub-ledger)
# ---------------------------------------------------------------------------


class ReferralBonusQuery(StrictSchema):
    month: str | None = Field(default=None, pattern=MONTH_PATTERN)
    keyword: str = Field(default="", max_length=100)


class ReferralBonusRecordOut(Schema):
    id: int
    source_kind: str
    source_kind_label: str
    import_batch_id: int | None = None
    person_id: int
    employee_no: str
    person_name: str
    employment_status: str
    employment_status_label: str
    payout_month: str
    amount: str
    source_key: str
    note: str
    created_by_name: str | None = None
    created_at: str


class ReferralBonusImportBatchOut(Schema):
    id: int
    month: str
    filename: str
    file_sha256: str
    row_count: int
    imported_count: int
    skipped_duplicate_count: int
    error_count: int
    status: str
    status_label: str
    errors: list[dict]
    note: str
    actor_name: str | None = None
    created_at: str


class ReferralBonusListOut(Schema):
    month: str | None = None
    total_count: int
    total_amount: str
    items: list[ReferralBonusRecordOut]
    batches: list[ReferralBonusImportBatchOut]


class ReferralMasterSyncIn(StrictSchema):
    month: str = Field(pattern=MONTH_PATTERN)


class ReferralMasterSyncOut(Schema):
    month: str
    scanned_snapshots: int
    created_count: int
    skipped_duplicate_count: int
    audit_log_id: int


# ---------------------------------------------------------------------------
# 5.2 Internship (AP) & Offline Minor-Language Commute (AL) + Anomalies
# ---------------------------------------------------------------------------


class EligibilityRowOut(Schema):
    person_id: int
    employee_no: str
    person_name: str
    department_name: str
    position_name: str
    work_location_name: str
    employment_type: str
    employment_type_label: str
    employment_status: str
    employment_status_label: str
    source_basis: str
    monthly_standard: str
    eligible: bool
    status_label: str
    note: str


class SubsidyAnomalyOut(Schema):
    id: int
    month: str
    anomaly_kind: str
    anomaly_kind_label: str
    person_id: int | None = None
    employee_no: str
    person_name: str
    position_name: str
    work_location_name: str
    summary: str
    details: dict
    is_resolved: bool
    resolved_note: str
    resolved_at: str | None = None
    created_at: str


class SubsidyPushLogOut(Schema):
    id: int
    month: str
    target_role_name: str
    recipient_count: int
    anomaly_count: int
    status: str
    status_label: str
    recipients: list[dict]
    failure_reason: str
    actor_name: str | None = None
    created_at: str


class SubsidyEligibilityOut(Schema):
    month: str
    internship_policy: SubsidyPolicyOut
    commute_policy: SubsidyPolicyOut
    internship_items: list[EligibilityRowOut]
    internship_eligible_count: int
    internship_excluded_count: int
    commute_items: list[EligibilityRowOut]
    commute_eligible_count: int
    anomalies: list[SubsidyAnomalyOut]
    open_anomaly_count: int
    recent_pushes: list[SubsidyPushLogOut]


class SubsidyAnomaliesPushIn(StrictSchema):
    month: str = Field(pattern=MONTH_PATTERN)
    target_role_name: str = Field(default="人事运营与薪酬部负责人", max_length=128)


class SubsidyAnomalyResolveIn(StrictSchema):
    resolution_note: NonEmpty = Field(max_length=500)


# ---------------------------------------------------------------------------
# 5.3 Retention Subsidy 50-Day Cumulative Engine
# ---------------------------------------------------------------------------


class RetentionQuery(StrictSchema):
    month: str = Field(pattern=MONTH_PATTERN)
    status: str = Field(default="", max_length=32)
    keyword: str = Field(default="", max_length=100)


class RetentionMonthlyLogOut(Schema):
    id: int
    month: str
    source_kind: str
    source_kind_label: str
    salary_line: str
    salary_line_label: str
    monthly_days: str
    cumulative_before: str
    cumulative_after: str
    triggered_qualified: bool
    note: str


class RetentionOpeningBatchOut(Schema):
    id: int
    cutoff_month: str
    filename: str
    file_sha256: str
    row_count: int
    imported_count: int
    error_count: int
    status: str
    status_label: str
    errors: list[dict]
    note: str
    actor_name: str | None = None
    created_at: str


class RetentionTenureRowOut(Schema):
    tenure_id: int
    person_id: int
    employee_no: str
    person_name: str
    department_name: str
    position_name: str
    work_location_name: str
    employment_type: str
    employment_status: str
    employment_status_label: str
    tenure_seq: int
    is_current: bool
    status: str
    status_label: str
    month_status_label: str
    payout_eligible_for_month: bool
    opening_days: str
    opening_cutoff_month: str | None = None
    cumulative_days: str
    threshold_days: str
    monthly_standard: str
    qualified_month: str | None = None
    effective_month: str | None = None
    synced_to_profile_at: str | None = None
    terminated_month: str | None = None
    termination_reason: str
    profile_retention_active: bool | None = None
    profile_retention_effective_month: str | None = None


class RetentionListOut(Schema):
    month: str
    policy: SubsidyPolicyOut
    sealed_attendance_available: bool
    accumulating_count: int
    qualified_pending_count: int
    active_for_month_count: int
    cancelled_or_reset_count: int
    items: list[RetentionTenureRowOut]
    opening_batches: list[RetentionOpeningBatchOut]


class RetentionTenureDetailItemOut(Schema):
    tenure_id: int
    tenure_seq: int
    is_current: bool
    status: str
    status_label: str
    opening_days: str
    opening_cutoff_month: str | None = None
    cumulative_days: str
    threshold_days: str
    monthly_standard: str
    qualified_month: str | None = None
    effective_month: str | None = None
    synced_to_profile_at: str | None = None
    terminated_month: str | None = None
    termination_reason: str
    logs: list[RetentionMonthlyLogOut]


class RetentionPersonDetailOut(Schema):
    person_id: int
    employee_no: str
    person_name: str
    department_name: str
    position_name: str
    work_location_name: str
    employment_type: str
    employment_status: str
    employment_status_label: str
    profile_retention_active: bool | None = None
    profile_retention_amount: str | None = None
    profile_retention_effective_month: str | None = None
    profile_retention_cancelled_month: str | None = None
    tenures: list[RetentionTenureDetailItemOut]


class RetentionSyncMonthIn(StrictSchema):
    month: str = Field(pattern=MONTH_PATTERN)


class RetentionSyncMonthOut(Schema):
    month: str
    processed_count: int
    newly_qualified_count: int
    synced_to_profile_count: int
    cancelled_conversion_count: int
    resigned_reset_count: int
    rehire_new_tenure_count: int
    audit_log_id: int


# ---------------------------------------------------------------------------
# 5.4 Training Subsidy Read-Only View + Exports
# ---------------------------------------------------------------------------


class TrainingSubsidyQuery(StrictSchema):
    month: str | None = Field(default=None, pattern=MONTH_PATTERN)
    basis: str = Field(default="", max_length=32)
    keyword: str = Field(default="", max_length=100)


class TrainingSubsidyRowOut(Schema):
    payable_id: int
    candidate_id: int
    candidate_name: str
    employee_no: str
    project_name: str
    department_name: str
    basis: str
    basis_label: str
    days: str
    amount: str
    downstream_locked_at: str | None = None
    revision_count: int
    updated_at: str


class TrainingSubsidyListOut(Schema):
    month: str | None = None
    total_count: int
    total_amount: str
    readonly_notice: str
    items: list[TrainingSubsidyRowOut]


class SubsidyCsvExportIn(StrictSchema):
    month: str | None = Field(default=None, pattern=MONTH_PATTERN)
    reason: str = Field(default="", max_length=500)


class SubsidyCsvExportOut(Schema):
    filename: str
    content_csv: str
    row_count: int
    export_sha256: str
    audit_log_id: int


class RetentionDetailQuery(StrictSchema):
    person_id: PositiveId
