"""薪资体系一期闭环四（五险独立参保档案、两轮增减员回执与重庆/成都双模板对账）契约。

边界声明：本闭环严格限定五险（养老、基本医疗、大额医疗互助、失业、工伤），严禁混入公积金。
"""

from __future__ import annotations

from decimal import Decimal

from pydantic import Field

from erp_server.business import NonEmpty, StrictSchema


class SocialSecurityCapabilitiesOut(StrictSchema):
    can_view: bool
    can_manage: bool
    can_export_sensitive: bool


class SocialEntityOptionOut(StrictSchema):
    id: int
    code: str
    name: str
    region_note: str
    is_enabled: bool


class SocialSecurityOverviewOut(StrictSchema):
    month: str
    entity_id: int | None = None
    capabilities: SocialSecurityCapabilitiesOut
    entities: list[SocialEntityOptionOut]
    total_profiles: int
    insured_count: int
    pending_add_count: int
    pending_remove_count: int
    deferred_count: int
    stopped_count: int
    exception_count: int
    first_half_pending_count: int
    second_half_pending_count: int
    remove_pending_count: int
    completed_task_count: int
    failed_task_count: int
    stop_reminder_working_day: str | None = None
    stop_reminder_due_count: int
    calendar_ready: bool
    calendar_error: str = ""
    summary_person_count: int
    personal_total: str
    company_total: str
    backpay_row_count: int
    tax_receipt_count: int
    tax_receipt_total: str
    detail_total: str
    tax_receipt_diff: str
    open_alert_count: int
    overdue_company_expense_count: int
    overdue_company_expense_total: str


class SocialBaseHistoryOut(StrictSchema):
    id: int
    effective_month: str
    previous_base: str | None = None
    new_base: str
    reason: str
    changed_by_name: str
    created_at: str


class SocialSecurityProfileOut(StrictSchema):
    id: int
    person_id: int
    employee_no: str
    person_name: str
    employment_type: str
    employment_status: str
    hire_date: str | None = None
    last_working_date: str | None = None
    payroll_entity_id: int
    payroll_entity_name: str
    city: str
    agency: str
    start_month: str | None = None
    stop_month: str | None = None
    contribution_base: str
    status: str
    status_label: str
    manual_enrolled: bool
    defer_or_proxy_note: str
    id_number_masked: str
    version: int
    updated_by_name: str
    updated_at: str
    base_histories: list[SocialBaseHistoryOut]


class SocialSecurityProfileListOut(StrictSchema):
    total: int
    items: list[SocialSecurityProfileOut]


class SocialSecurityProfileUpsertIn(StrictSchema):
    person_id: int = Field(gt=0)
    payroll_entity_id: int = Field(gt=0)
    city: NonEmpty = Field(max_length=64)
    agency: str = Field(default="", max_length=128)
    start_month: str | None = Field(default=None, pattern=r"^[0-9]{4}-[0-9]{2}$")
    stop_month: str | None = Field(default=None, pattern=r"^[0-9]{4}-[0-9]{2}$")
    contribution_base: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    base_effective_month: str | None = Field(default=None, pattern=r"^[0-9]{4}-[0-9]{2}$")
    base_change_reason: str = Field(default="", max_length=500)
    status: str | None = Field(default=None, max_length=24)
    manual_enrolled: bool = False
    defer_or_proxy_note: str = Field(default="", max_length=500)
    version: int | None = Field(default=None, ge=1)


class SocialSecurityPersonOptionOut(StrictSchema):
    person_id: int
    employee_no: str
    person_name: str
    employment_type: str
    employment_status: str
    hire_date: str | None = None
    has_social_profile: bool
    default_entity_id: int | None = None
    default_entity_name: str


class SocialSecurityPersonOptionsOut(StrictSchema):
    items: list[SocialSecurityPersonOptionOut]


class PersonSocialMonthlyRowOut(StrictSchema):
    fee_month: str
    payroll_entity_name: str
    personal_pension: str
    personal_medical: str
    personal_unemployment: str
    personal_total: str
    company_total: str
    has_backpay: bool
    is_company_borne_overdue: bool
    reconciliation_status: str
    reconciliation_status_label: str


class PersonSocialSecuritySummaryOut(StrictSchema):
    person_id: int
    has_profile: bool
    profile: SocialSecurityProfileOut | None = None
    recent_summaries: list[PersonSocialMonthlyRowOut]


class SocialChangeTaskOut(StrictSchema):
    id: int
    person_id: int
    profile_id: int | None = None
    employee_no: str
    person_name: str
    employment_status: str
    payroll_entity_id: int
    payroll_entity_name: str
    city: str
    month: str
    task_type: str
    task_type_label: str
    batch_round: str
    batch_round_label: str
    status: str
    status_label: str
    trigger_source: str
    trigger_source_label: str
    trigger_date: str | None = None
    effective_month: str | None = None
    merged_into_month: str | None = None
    id_number_masked: str
    contribution_base: str
    receipt_file_id: int | None = None
    receipt_file_name: str
    receipt_download_url: str
    receipt_uploaded_at: str | None = None
    failure_reason: str
    note: str
    version: int
    handled_by_name: str
    handled_at: str | None = None
    updated_at: str


class SocialChangeTaskListOut(StrictSchema):
    month: str
    total: int
    first_half_count: int
    second_half_count: int
    remove_count: int
    items: list[SocialChangeTaskOut]


class SocialTasksSyncIn(StrictSchema):
    month: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}$")
    entity_id: int | None = Field(default=None, gt=0)


class SocialTasksSyncOut(StrictSchema):
    month: str
    created_count: int
    existing_count: int
    first_half_created: int
    second_half_created: int
    remove_created: int
    entity_transfer_created: int


class SocialTasksMergeNextMonthIn(StrictSchema):
    month: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}$")
    task_ids: list[int] = Field(default_factory=list)


class SocialTasksMergeNextMonthOut(StrictSchema):
    source_month: str
    target_month: str
    merged_count: int
    skipped_count: int
    merged_task_ids: list[int]


class SocialTaskSubmitIn(StrictSchema):
    version: int = Field(ge=1)
    note: str = Field(default="", max_length=500)


class SocialTaskFailIn(StrictSchema):
    version: int = Field(ge=1)
    failure_reason: NonEmpty = Field(max_length=500)
    note: str = Field(default="", max_length=500)


class SocialTaskExportIn(StrictSchema):
    month: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}$")
    entity_id: int | None = Field(default=None, gt=0)
    batch_round: str | None = Field(default=None, max_length=32)
    task_type: str | None = Field(default=None, max_length=24)
    include_plaintext_id: bool = False
    reason: str = Field(default="", max_length=300)


class SocialCsvExportOut(StrictSchema):
    filename: str
    content_csv: str
    row_count: int
    export_sha256: str
    audit_log_id: int


class StopReminderItemOut(StrictSchema):
    person_id: int
    employee_no: str
    person_name: str
    payroll_entity_id: int | None = None
    payroll_entity_name: str
    profile_status: str
    profile_status_label: str
    last_working_date: str
    has_remove_task: bool
    remove_task_status: str
    remove_task_status_label: str


class StopReminderOverviewOut(StrictSchema):
    month: str
    third_last_working_day: str
    month_working_days: int
    is_due_or_past: bool
    pending_count: int
    items: list[StopReminderItemOut]


class StopReminderPushIn(StrictSchema):
    month: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}$")


class StopReminderPushOut(StrictSchema):
    month: str
    third_last_working_day: str
    pending_count: int
    recipient_count: int
    notice_ids: list[int]


class SocialImportFileSummaryOut(StrictSchema):
    filename: str
    template_type: str
    template_label: str
    detected_month: str | None = None
    detected_insurance_type: str | None = None
    detected_payer_side: str | None = None
    needs_label_confirmation: bool
    row_count: int
    valid_count: int
    duplicate_count: int
    backpay_count: int
    tax_receipt_count: int
    error_count: int
    personal_total: str
    company_total: str
    tax_receipt_total: str
    warnings: list[str]


class SocialImportPreviewErrorOut(StrictSchema):
    filename: str
    row_no: int
    field: str
    message: str


class SocialImportPreviewOut(StrictSchema):
    payroll_entity_id: int
    payroll_entity_name: str
    default_month: str
    file_count: int
    total_detail_rows: int
    new_detail_rows: int
    skipped_duplicate_rows: int
    backpay_row_count: int
    tax_receipt_count: int
    error_count: int
    can_confirm: bool
    personal_total: str
    company_total: str
    tax_receipt_total: str
    files: list[SocialImportFileSummaryOut]
    errors: list[SocialImportPreviewErrorOut]


class SocialImportBatchOut(StrictSchema):
    id: int
    payroll_entity_id: int
    payroll_entity_name: str
    default_month: str
    file_count: int
    total_detail_rows: int
    imported_detail_rows: int
    skipped_duplicate_rows: int
    backpay_row_count: int
    tax_receipt_count: int
    personal_total: str
    company_total: str
    note: str
    files_summary: list[dict]
    imported_by_name: str
    created_at: str


class SocialImportConfirmOut(StrictSchema):
    batch: SocialImportBatchOut
    affected_fee_months: list[str]
    reconciled_alert_count: int
    overdue_company_expense_count: int
    audit_log_id: int


class SocialTaxReceiptOut(StrictSchema):
    id: int
    batch_id: int
    payroll_entity_id: int
    payroll_entity_name: str
    fee_month: str
    tax_receipt_no: str
    levy_project: str
    levy_item: str
    paid_amount: str
    period_start: str
    period_end: str
    entry_date: str | None = None
    payment_date: str | None = None
    invoice_date: str | None = None
    agency: str
    source_filename: str


class SocialMonthlySummaryOut(StrictSchema):
    id: int
    payroll_entity_id: int
    payroll_entity_name: str
    fee_month: str
    person_id: int | None = None
    employee_no: str
    person_name: str
    id_number_masked: str
    personal_pension: str
    personal_medical: str
    personal_unemployment: str
    personal_total: str
    company_total: str
    has_backpay: bool
    is_company_borne_overdue: bool
    reconciliation_status: str
    reconciliation_status_label: str
    detail_row_count: int
    updated_at: str


class SocialReconciliationAlertOut(StrictSchema):
    id: int
    payroll_entity_id: int
    payroll_entity_name: str
    fee_month: str
    alert_kind: str
    alert_kind_label: str
    person_id: int | None = None
    employee_no: str
    person_name: str
    id_number_masked: str
    summary: str
    detail_json: dict
    is_resolved: bool
    resolve_note: str
    resolved_by_name: str
    resolved_at: str | None = None
    updated_at: str


class SocialOverdueCompanyExpenseOut(StrictSchema):
    id: int
    payroll_entity_id: int
    payroll_entity_name: str
    fee_month: str
    person_id: int
    employee_no: str
    person_name: str
    source_type: str
    source_type_label: str
    resignation_last_working_date: str | None = None
    personal_amount: str
    company_amount: str
    total_amount: str
    reason_note: str
    updated_at: str


class SocialPaymentsLedgerOut(StrictSchema):
    fee_month: str
    entity_id: int | None = None
    summary_count: int
    personal_pension_total: str
    personal_medical_total: str
    personal_unemployment_total: str
    personal_total: str
    company_total: str
    detail_grand_total: str
    tax_receipt_count: int
    tax_receipt_total: str
    tax_receipt_diff: str
    open_alert_count: int
    alert_counts_by_kind: dict[str, int]
    overdue_expense_count: int
    overdue_expense_total: str
    summaries: list[SocialMonthlySummaryOut]
    tax_receipts: list[SocialTaxReceiptOut]
    alerts: list[SocialReconciliationAlertOut]
    overdue_expenses: list[SocialOverdueCompanyExpenseOut]
    batches: list[SocialImportBatchOut]


class SocialReconcileIn(StrictSchema):
    fee_month: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}$")
    entity_id: int | None = Field(default=None, gt=0)


class SocialReconcileOut(StrictSchema):
    fee_month: str
    entity_ids: list[int]
    summary_count: int
    open_alert_count: int
    overdue_expense_count: int


class SocialAlertResolveIn(StrictSchema):
    resolve_note: NonEmpty = Field(max_length=500)


class SocialAlertsPushIn(StrictSchema):
    fee_month: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}$")
    entity_id: int | None = Field(default=None, gt=0)


class SocialAlertsPushOut(StrictSchema):
    fee_month: str
    open_alert_count: int
    recipient_count: int
    notice_ids: list[int]


class SocialLedgerExportIn(StrictSchema):
    fee_month: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}$")
    entity_id: int | None = Field(default=None, gt=0)
    reason: str = Field(default="", max_length=300)


class SocialOverviewQuery(StrictSchema):
    month: str | None = Field(default=None, pattern=r"^[0-9]{4}-[0-9]{2}$")
    entity_id: int | None = Field(default=None, gt=0)


class SocialProfilesQuery(StrictSchema):
    entity_id: int | None = Field(default=None, gt=0)
    city: str | None = Field(default=None, max_length=64)
    status: str | None = Field(default=None, max_length=24)
    search: str | None = Field(default=None, max_length=128)


class SocialPersonOptionsQuery(StrictSchema):
    search: str | None = Field(default=None, max_length=128)
    limit: int = Field(default=50, ge=1, le=200)


class SocialTasksQuery(StrictSchema):
    month: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}$")
    entity_id: int | None = Field(default=None, gt=0)
    batch_round: str | None = Field(default=None, max_length=32)
    task_type: str | None = Field(default=None, max_length=24)
    status: str | None = Field(default=None, max_length=16)


class SocialStopReminderQuery(StrictSchema):
    month: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}$")


class SocialPaymentsLedgerQuery(StrictSchema):
    fee_month: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}$")
    entity_id: int | None = Field(default=None, gt=0)
    alert_kind: str | None = Field(default=None, max_length=40)
