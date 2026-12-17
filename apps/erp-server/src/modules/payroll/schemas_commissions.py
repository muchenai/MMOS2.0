"""薪资体系一期闭环五（财务提成导入、PM 历史亏损台账与 Offer 保底就高核算）API/CLI 契约。"""

from __future__ import annotations

from decimal import Decimal

from pydantic import Field

from erp_server.business import NonEmpty, StrictSchema


class CommissionCapabilitiesOut(StrictSchema):
    can_view: bool
    can_manage: bool


class CommissionBatchSummaryOut(StrictSchema):
    id: int
    month: str
    batch_version: int
    status: str
    source_filename: str
    source_sha256: str
    row_count: int
    total_commission: str
    loss_alert_count: int
    note: str
    imported_by_name: str
    created_at: str


class CommissionPreviewErrorOut(StrictSchema):
    row_no: int
    employee_no: str
    person_name: str
    field: str
    message: str


class CommissionPreviewRowOut(StrictSchema):
    row_no: int
    person_id: int
    employee_no: str
    person_name: str
    person_category: str
    person_category_label: str
    finance_commission: str
    has_unsettled_loss_alert: bool
    unsettled_loss_snapshot: str
    remarks: str


class CommissionImportPreviewOut(StrictSchema):
    month: str
    sheet_name: str
    source_filename: str
    source_sha256: str
    total_rows: int
    valid_rows: int
    error_count: int
    total_commission: str
    loss_alert_count: int
    can_confirm: bool
    errors: list[CommissionPreviewErrorOut]
    preview_rows: list[CommissionPreviewRowOut]


class CommissionImportConfirmOut(StrictSchema):
    month: str
    batch: CommissionBatchSummaryOut
    superseded_batch_id: int | None = None
    audit_log_id: int


class CommissionImportRowOut(StrictSchema):
    id: int
    batch_id: int
    month: str
    person_id: int
    employee_no: str
    person_name: str
    person_category: str
    person_category_label: str
    finance_commission: str
    has_unsettled_loss_alert: bool
    unsettled_loss_snapshot: str
    loss_alert_acknowledged: bool
    loss_alert_ack_note: str
    loss_alert_ack_by_name: str
    loss_alert_ack_at: str | None = None
    remarks: str
    source_row_no: int
    updated_at: str


class CommissionImportRowRemarksIn(StrictSchema):
    remarks: str = Field(default="", max_length=500)


class CommissionLossAlertAckIn(StrictSchema):
    note: str = Field(default="", max_length=500)


class CommissionFinalResultOut(StrictSchema):
    id: int
    month: str
    batch_id: int | None = None
    person_id: int
    employee_no: str
    person_name: str
    person_category: str
    person_category_label: str
    finance_commission: str
    offer_monthly_guarantee: str | None = None
    offer_guarantee_until: str | None = None
    month_working_days: int | None = None
    guarantee_working_days: int | None = None
    prorated_guarantee: str
    hit_source: str
    hit_source_label: str
    final_commission: str
    has_unsettled_loss_alert: bool
    unsettled_loss_balance: str
    loss_alert_acknowledged: bool
    loss_alert_ack_note: str
    import_row_id: int | None = None
    remarks: str
    calculated_at: str


class CommissionOverviewOut(StrictSchema):
    month: str
    capabilities: CommissionCapabilitiesOut
    active_batch: CommissionBatchSummaryOut | None = None
    batches: list[CommissionBatchSummaryOut]
    has_final_results: bool
    last_calculated_at: str | None = None
    total_finance_commission: str
    total_final_commission: str
    guarantee_hit_count: int
    guarantee_no_project_count: int
    unsettled_loss_alert_count: int
    unacknowledged_loss_alert_count: int
    positive_manager_pool_count: int


class CommissionBatchesListOut(StrictSchema):
    month: str
    total: int
    items: list[CommissionBatchSummaryOut]


class CommissionResultsListOut(StrictSchema):
    month: str
    batch_id: int | None = None
    has_final_results: bool
    total: int
    items: list[CommissionFinalResultOut]
    import_rows: list[CommissionImportRowOut]


class CommissionCalculateIn(StrictSchema):
    month: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}$")


class CommissionCalculateOut(StrictSchema):
    month: str
    batch_id: int | None = None
    month_working_days: int
    result_count: int
    guarantee_hit_count: int
    guarantee_no_project_count: int
    total_finance_commission: str
    total_final_commission: str
    positive_manager_pool_count: int
    audit_log_id: int


class PmLossOpeningBatchOut(StrictSchema):
    id: int
    month: str
    source_filename: str
    source_sha256: str
    row_count: int
    total_opening_balance: str
    note: str
    imported_by_name: str
    created_at: str


class PmLossOpeningImportOut(StrictSchema):
    month: str
    batch_id: int | None = None
    source_filename: str
    source_sha256: str
    total_rows: int
    imported_count: int
    error_count: int
    total_opening_balance: str
    errors: list[CommissionPreviewErrorOut]
    audit_log_id: int | None = None


class PmLossEntryOut(StrictSchema):
    id: int
    person_id: int
    employee_no: str
    person_name: str
    month: str
    opening_balance: str
    new_loss_amount: str
    offset_amount: str
    ending_balance: str
    basis_note: str
    source_type: str
    source_type_label: str
    opening_batch_id: int | None = None
    version: int
    updated_by_name: str
    updated_at: str


class PmLossListOut(StrictSchema):
    month: str
    total: int
    unsettled_count: int
    total_ending_balance: str
    opening_batches: list[PmLossOpeningBatchOut]
    items: list[PmLossEntryOut]


class PmLossPersonOptionOut(StrictSchema):
    person_id: int
    employee_no: str
    person_name: str
    employment_status: str
    previous_ending_balance: str
    previous_month: str | None = None


class PmLossPersonOptionsOut(StrictSchema):
    month: str
    items: list[PmLossPersonOptionOut]


class PmLossEntrySaveIn(StrictSchema):
    person_id: int = Field(ge=1)
    month: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}$")
    opening_balance: Decimal | None = Field(
        default=None, ge=Decimal("0"), le=Decimal("9999999999.99")
    )
    new_loss_amount: Decimal = Field(
        default=Decimal("0.00"), ge=Decimal("0"), le=Decimal("9999999999.99")
    )
    offset_amount: Decimal = Field(
        default=Decimal("0.00"), ge=Decimal("0"), le=Decimal("9999999999.99")
    )
    basis_note: NonEmpty = Field(max_length=500)
    version: int | None = Field(default=None, ge=1)


class PositiveManagerPoolRowOut(StrictSchema):
    rank: int
    person_id: int
    employee_no: str
    person_name: str
    finance_commission: str
    final_commission: str
    hit_source: str
    hit_source_label: str
    has_unsettled_loss_alert: bool
    unsettled_loss_balance: str
    remarks: str


class PositiveManagerPoolOut(StrictSchema):
    month: str
    batch_id: int | None = None
    total: int
    total_finance_commission: str
    items: list[PositiveManagerPoolRowOut]


class CommissionCsvExportOut(StrictSchema):
    filename: str
    content_csv: str
    row_count: int
    export_sha256: str
    audit_log_id: int


class CommissionMonthQuery(StrictSchema):
    month: str | None = Field(default=None, pattern=r"^[0-9]{4}-[0-9]{2}$")


class CommissionResultsQuery(StrictSchema):
    month: str | None = Field(default=None, pattern=r"^[0-9]{4}-[0-9]{2}$")
    batch_id: int | None = Field(default=None, ge=1)
    person_category: str = Field(default="", max_length=24)
    hit_source: str = Field(default="", max_length=32)
    search: str = Field(default="", max_length=120)
    only_loss_alerts: bool = False


class PmLossListQuery(StrictSchema):
    month: str | None = Field(default=None, pattern=r"^[0-9]{4}-[0-9]{2}$")
    search: str = Field(default="", max_length=120)
    only_unsettled: bool = False


class PmLossPersonOptionsQuery(StrictSchema):
    month: str | None = Field(default=None, pattern=r"^[0-9]{4}-[0-9]{2}$")
    search: str = Field(default="", max_length=120)


class CommissionExportIn(StrictSchema):
    month: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}$")
