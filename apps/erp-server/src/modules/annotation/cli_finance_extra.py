"""Phase 2 CLI adapter for finance, billing applications, cash, banking & loan offsets."""

from __future__ import annotations

import hashlib
from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from django.db import transaction
from django.shortcuts import get_object_or_404
from ninja import Schema
from ninja.errors import HttpError
from pydantic import Field, field_validator

from erp_server.business import NonEmpty, PositiveId, StrictSchema
from erp_server.cli_helpers import (
    IDEMPOTENCY_KEY_SCHEMA,
    EmptyInput,
    OffsetPageInput,
    ProjectPageInput,
    SearchPageInput,
    _strict_money,
    download_spec,
    facts_digest,
    paged_output,
    read_spec,
    strict_input_from,
    upload_spec,
    with_pagination,
    write_spec,
)
from erp_server.command_contracts import OperationSpec, SensitivePreview
from modules.iam.services import require_finance_fields, require_finance_workspace
from modules.integration.services import inspect_file_reference, prepare_file_reference
from modules.organization.services import lock_structure_mutation

from .acceptance_api import BillingRequestOut, BillingRequestPage
from .acceptance_schemas import AcceptanceGroupOut, AcceptanceGroupPage
from .bank_import_schemas import (
    BankImportCancel,
    BankImportConfirm,
    BankImportOut,
    BankImportPage,
)
from .bank_schemas import (
    BankAccountInput,
    BankAccountOut,
    BankAccountPage,
    BankAccountPatch,
    BankAttributionInput,
    BankBalancesOut,
    BankCancelInput,
    BankInput,
    BankOpeningInput,
    BankOpeningPage,
    BankOut,
    BankPage,
    BankPatch,
    BankReconciliationInput,
    BankReconciliationOut,
    BankReconciliationPage,
    BankTransferInput,
    BankTransferIntentInput,
    BankTransferIntentOut,
    BankTransferOut,
    BankTransferPage,
)
from .billing_application_schemas import (
    BillingApplicationAction,
    BillingApplicationCandidatePage,
    BillingApplicationCompanyConfirm,
    BillingApplicationCreate,
    BillingApplicationOut,
    BillingApplicationPage,
    BillingApplicationStatus,
    InvoiceMatterPage,
    InvoiceMatterStatus,
)
from .cash_adjustment_schemas import (
    CashReconciliationPage,
    CashReviewPreviewInput,
    CashReviewPreviewOut,
)
from .cash_balance_schemas import (
    CashBalanceOut,
    CashOpeningConfirmInput,
    CashOpeningHistoryPage,
)
from .cash_schemas import (
    CashEntryOut,
    CashEntryPage,
    CashJournalSummary,
    CashOverviewOut,
    CashPurpose,
    CashTargetPage,
)
from .customer_companies_schemas import CustomerCompanyPage
from .expense_loan_offset_schemas import (
    ExpenseLoanCandidatePage,
    ExpenseLoanOffsetDetail,
    ExpenseLoanOffsetReverse,
)
from .settlement_schemas import (
    BillingApplicationInvoiceCreate,
    SettlementAllocationOptions,
    SettlementBillingTrend,
    SettlementInvoiceOptions,
    SettlementInvoiceOut,
    SettlementInvoicePage,
    SettlementInvoiceSummary,
    SettlementReceiptOut,
    SettlementReceiptPage,
    SettlementReceiptSummary,
    SettlementReceivableAging,
    SettlementReceivablePage,
    SettlementReceivableSummary,
)
from .use_cases.settlement_scope import project_scoped_settlements

_PREFIX = "/api/v1/annotation-projects/"
_SHORT_KEY_SCHEMA = {**IDEMPOTENCY_KEY_SCHEMA, "maxLength": 64}


def _derived_key(command_id: str, actor_id: int, key: str) -> str:
    return hashlib.sha256(f"{command_id}:{actor_id}:{key}".encode()).hexdigest()


# ---------------------------------------------------------------------------
# Strict Input Schemas (Reads, Download, Upload, Writes, Sensitive, Retired)
# ---------------------------------------------------------------------------


class BankAccountListInput(SearchPageInput):
    bank_id: PositiveId | None = None
    status: str | None = None


class BankAccountOptionsInput(OffsetPageInput):
    include_inactive: bool = False


class BankAccountIdInput(StrictSchema):
    account_id: PositiveId


class BankAccountPageInput(OffsetPageInput):
    account_id: PositiveId


class DateRangeInput(StrictSchema):
    date_from: date | None = None
    date_to: date | None = None


class BankTransferCandidatesInput(OffsetPageInput):
    entry_id: PositiveId | None = None


class BankImportListInput(OffsetPageInput):
    account_id: PositiveId | None = None


class BankImportBatchIdInput(StrictSchema):
    batch_id: PositiveId


class BankImportPreviewInput(StrictSchema):
    account_id: PositiveId
    file: NonEmpty = Field(max_length=500)


class CashOverviewInput(DateRangeInput):
    payer: Annotated[str, Field(max_length=200)] | None = None
    grain: Literal["day", "month"] = "day"


class CashJournalListInput(OffsetPageInput):
    date_from: date | None = None
    date_to: date | None = None
    payer: Annotated[str, Field(max_length=200)] | None = None
    direction: Literal["all", "income", "expense", "net"] = "all"
    category: Annotated[str, Field(max_length=200)] | None = None
    inclusion_state: Literal["PENDING_REVIEW", "POSTED", "EXCLUDED"] | None = None
    bank_account_id: PositiveId | None = None
    bank_id: PositiveId | None = None
    unassigned: bool = False
    legacy_funds_kind: Literal["UNASSIGNED", "CASH", "PLATFORM"] | None = None
    effective_only: bool = False
    unallocated_only: bool = False


class CashTargetsInput(SearchPageInput):
    direction: Literal["income", "expense"]


class CashEntryIdInput(StrictSchema):
    entry_id: PositiveId


class ExpenseIdInput(StrictSchema):
    expense_id: PositiveId


class ExpenseCandidatesInput(OffsetPageInput):
    expense_id: PositiveId


class BillingApplicationListInput(SearchPageInput):
    status: BillingApplicationStatus | None = None
    project_id: PositiveId | None = None


class BillingApplicationCandidatesInput(SearchPageInput):
    customer_id: PositiveId | None = None


class BillingApplicationIdInput(StrictSchema):
    application_id: PositiveId


class BillingApplicationCompaniesInput(SearchPageInput):
    application_id: PositiveId


class InvoiceMatterListInput(SearchPageInput):
    project_id: PositiveId | None = None
    status: InvoiceMatterStatus | None = None


class ProjectInvoiceMatterListInput(ProjectPageInput):
    search: Annotated[str, Field(max_length=200)] = ""
    status: InvoiceMatterStatus | None = None


class ProjectBillingApplicationGetInput(StrictSchema):
    project_id: PositiveId
    application_id: PositiveId


class ProjectBillingRequestsInput(ProjectPageInput):
    search: Annotated[str, Field(max_length=200)] = ""
    status: Literal["PENDING", "COMPLETED"] | None = None


class ProjectBillingRequestGetInput(StrictSchema):
    project_id: PositiveId
    request_id: PositiveId


class FinanceGroupListInput(SearchPageInput):
    project_id: PositiveId | None = None


class FinanceGroupIdInput(StrictSchema):
    group_id: PositiveId


class ProjectSearchPageInput(ProjectPageInput):
    search: Annotated[str, Field(max_length=200)] = ""


class ProjectFinanceGroupGetInput(StrictSchema):
    project_id: PositiveId
    group_id: PositiveId


class ProjectSettlementInvoiceGetInput(StrictSchema):
    project_id: PositiveId
    invoice_id: PositiveId


class ProjectSettlementReceiptGetInput(StrictSchema):
    project_id: PositiveId
    receipt_id: PositiveId


class ProjectSettlementReceivablesInput(ProjectSearchPageInput):
    outstanding_only: bool = False


class InvoiceIdInput(StrictSchema):
    invoice_id: PositiveId


class ReceiptIdInput(StrictSchema):
    receipt_id: PositiveId


class BinaryStreamOut(Schema):
    ok: bool = True


class DisabledInput(StrictSchema):
    pass


class DisabledOut(Schema):
    pass


# --- Strict money-string schemas for Cash & Loan Offset sensitive mutations ---


class CliCashAllocationInput(StrictSchema):
    id: UUID | None = None
    category: str = Field(default="", max_length=200)
    object_key: str = Field(default="", max_length=300)
    amount: str
    receivable_id: PositiveId | None = None
    finance_approval_id: PositiveId | None = None

    @field_validator("amount", mode="before")
    @classmethod
    def amount_string(cls, value):
        return _strict_money(value)


class CliCashEntryCreateInput(StrictSchema):
    bank_account_id: PositiveId | None = None
    purpose: CashPurpose = "BUSINESS"
    evidence_reference: str = Field(default="", max_length=1000)
    transaction_reference: str = Field(default="", max_length=200)
    reference_scope: str = Field(default="", max_length=200)
    currency: Literal["CNY"] = "CNY"
    business_date: date
    payer: str = Field(default="", max_length=200)
    summary: NonEmpty = Field(max_length=1000)
    income: str = "0.00"
    expense: str = "0.00"
    is_opening: bool = False
    remarks: str = Field(default="", max_length=10000)
    allocations: list[CliCashAllocationInput] = Field(default_factory=list, max_length=200)

    @field_validator("income", "expense", mode="before")
    @classmethod
    def money_string(cls, value):
        return _strict_money(value)


class CliCashAllocationAppendInput(StrictSchema):
    entry_id: PositiveId
    version: PositiveId
    allocations: list[CliCashAllocationInput] = Field(min_length=1, max_length=200)


class CliCashAllocationChangeInput(StrictSchema):
    entry_id: PositiveId
    allocation_id: UUID
    version: PositiveId
    reason: NonEmpty = Field(max_length=1000)
    finance_approval_id: PositiveId
    amount: str

    @field_validator("amount", mode="before")
    @classmethod
    def amount_string(cls, value):
        return _strict_money(value)


class CliCashAllocationUnlinkInput(StrictSchema):
    entry_id: PositiveId
    allocation_id: UUID
    version: PositiveId
    reason: NonEmpty = Field(max_length=1000)


class CliCashReturnAllocationInput(StrictSchema):
    original_allocation_id: UUID
    amount: str

    @field_validator("amount", mode="before")
    @classmethod
    def amount_string(cls, value):
        return _strict_money(value)


class CliCashRefundInput(StrictSchema):
    entry_id: PositiveId
    bank_account_id: PositiveId | None = None
    return_allocations: list[CliCashReturnAllocationInput] = Field(
        default_factory=list, max_length=200
    )
    version: PositiveId
    kind: Literal["REFUND", "LOAN_REPAYMENT"]
    business_date: date
    amount: str
    summary: NonEmpty = Field(max_length=1000)
    reason: NonEmpty = Field(max_length=1000)
    evidence_reference: NonEmpty = Field(max_length=1000)

    @field_validator("amount", mode="before")
    @classmethod
    def amount_string(cls, value):
        return _strict_money(value)


class CliCashCorrectionInput(StrictSchema):
    entry_id: PositiveId
    version: PositiveId
    reason: NonEmpty = Field(max_length=1000)
    evidence_reference: NonEmpty = Field(max_length=1000)
    replacement: CliCashEntryCreateInput | None = None


class CliExpenseLoanOffsetLine(StrictSchema):
    loan_allocation_id: UUID
    amount: str

    @field_validator("amount", mode="before")
    @classmethod
    def amount_string(cls, value):
        return _strict_money(value)


class CliExpenseLoanOffsetCreateInput(StrictSchema):
    expense_id: PositiveId
    lines: list[CliExpenseLoanOffsetLine] = Field(min_length=1, max_length=100)


# --- Derived Strict Schemas ---

CashReviewPreviewCliInput = strict_input_from(
    "CliCashReviewPreviewInput",
    CashReviewPreviewInput,
    extra_fields={"entry_id": (PositiveId, ...)},
)
BankUpdateInput = strict_input_from(
    "CliBankUpdateInput",
    BankPatch,
    extra_fields={"bank_id": (PositiveId, ...)},
)
BillingApplicationCancelInput = strict_input_from(
    "CliBillingApplicationCancelInput",
    BillingApplicationAction,
    extra_fields={"application_id": (PositiveId, ...)},
)
FinanceBillingApplicationActionInput = strict_input_from(
    "CliFinanceBillingApplicationActionInput",
    BillingApplicationAction,
    extra_fields={"application_id": (PositiveId, ...)},
    exclude=("idempotency_key",),
)
FinanceBillingApplicationConfirmCompanyInput = strict_input_from(
    "CliFinanceBillingApplicationConfirmCompanyInput",
    BillingApplicationCompanyConfirm,
    extra_fields={"application_id": (PositiveId, ...)},
    exclude=("idempotency_key",),
)
BillingApplicationInvoiceCreateInput = strict_input_from(
    "CliBillingApplicationInvoiceCreateInput",
    BillingApplicationInvoiceCreate,
    exclude=("idempotency_key",),
    strict_money_fields=("quantity", "unit_price", "tax_rate"),
)
BankAccountUpdateInput = strict_input_from(
    "CliBankAccountUpdateInput",
    BankAccountPatch,
    extra_fields={"account_id": (PositiveId, ...)},
)
BankAccountOpeningInput = strict_input_from(
    "CliBankAccountOpeningInput",
    BankOpeningInput,
    extra_fields={"account_id": (PositiveId, ...)},
    exclude=("idempotency_key",),
    strict_money_fields=("opening_amount",),
)
BankAccountReconciliationInput = strict_input_from(
    "CliBankAccountReconciliationInput",
    BankReconciliationInput,
    extra_fields={"account_id": (PositiveId, ...)},
    exclude=("idempotency_key",),
    strict_money_fields=("actual_balance",),
)
CashBankAccountAssignInput = strict_input_from(
    "CliCashBankAccountAssignInput",
    BankAttributionInput,
    extra_fields={"entry_id": (PositiveId, ...)},
    exclude=("idempotency_key",),
)
BankTransferCreateInput = strict_input_from(
    "CliBankTransferCreateInput",
    BankTransferInput,
    exclude=("idempotency_key",),
)
BankTransferCancelInput = strict_input_from(
    "CliBankTransferCancelInput",
    BankCancelInput,
    extra_fields={"transfer_id": (PositiveId, ...)},
    exclude=("idempotency_key",),
)
BankTransferIntentCreateInput = strict_input_from(
    "CliBankTransferIntentCreateInput",
    BankTransferIntentInput,
    exclude=("idempotency_key",),
)
BankTransferIntentCancelInput = strict_input_from(
    "CliBankTransferIntentCancelInput",
    BankCancelInput,
    extra_fields={"intent_id": (PositiveId, ...)},
    exclude=("idempotency_key",),
)
BankImportConfirmInput = strict_input_from(
    "CliBankImportConfirmInput",
    BankImportConfirm,
    extra_fields={"batch_id": (PositiveId, ...)},
    exclude=("idempotency_key", "review_only"),
)
BankImportCancelInput = strict_input_from(
    "CliBankImportCancelInput",
    BankImportCancel,
    extra_fields={"batch_id": (PositiveId, ...)},
    exclude=("idempotency_key",),
)
CashReviewConfirmInput = strict_input_from(
    "CliCashReviewConfirmInput",
    CashOpeningConfirmInput,
    extra_fields={"entry_id": (PositiveId, ...)},
    exclude=("idempotency_key",),
)
ExpenseLoanOffsetReverseInput = strict_input_from(
    "CliExpenseLoanOffsetReverseInput",
    ExpenseLoanOffsetReverse,
    extra_fields={"expense_id": (PositiveId, ...), "offset_id": (PositiveId, ...)},
    exclude=("idempotency_key",),
)


# ---------------------------------------------------------------------------
# Operation Specs (86 commands)
# ---------------------------------------------------------------------------

_READ_SPECS: tuple[OperationSpec, ...] = (
    # Banking & bank imports
    read_spec(
        "bank.list",
        "bank:read",
        OffsetPageInput,
        paged_output(BankPage),
        f"GET {_PREFIX}banks",
        group="settlement",
        title_zh="银行列表",
    ),
    read_spec(
        "bank-account.list",
        "bank:read",
        BankAccountListInput,
        paged_output(BankAccountPage),
        f"GET {_PREFIX}bank-accounts",
        group="settlement",
        title_zh="银行账户列表",
    ),
    read_spec(
        "bank-account.options",
        "bank:read",
        BankAccountOptionsInput,
        paged_output(BankAccountPage),
        f"GET {_PREFIX}bank-account-options",
        group="settlement",
        title_zh="银行账户选项",
    ),
    read_spec(
        "bank-account.get",
        "bank:read",
        BankAccountIdInput,
        BankAccountOut,
        f"GET {_PREFIX}bank-accounts/{{account_id}}",
        group="settlement",
        title_zh="银行账户详情",
    ),
    read_spec(
        "bank-account.opening-history",
        "bank:read",
        BankAccountPageInput,
        paged_output(BankOpeningPage),
        f"GET {_PREFIX}bank-accounts/{{account_id}}/opening-history",
        group="settlement",
        title_zh="银行账户期初历史",
    ),
    read_spec(
        "bank-account.reconciliations.list",
        "bank:read",
        BankAccountPageInput,
        paged_output(BankReconciliationPage),
        f"GET {_PREFIX}bank-accounts/{{account_id}}/reconciliations",
        group="settlement",
        title_zh="银行账户余额核对历史",
    ),
    read_spec(
        "bank.balances",
        "bank:read",
        DateRangeInput,
        BankBalancesOut,
        f"GET {_PREFIX}bank-balances",
        group="settlement",
        title_zh="银行与账户余额总览",
    ),
    read_spec(
        "bank-transfer.candidates",
        "bank-transfer:read",
        BankTransferCandidatesInput,
        paged_output(BankTransferPage),
        f"GET {_PREFIX}bank-transfers/candidates",
        group="settlement",
        title_zh="银行内部转账候选与意向",
    ),
    read_spec(
        "bank-import.list",
        "bank-import:read",
        BankImportListInput,
        paged_output(BankImportPage),
        f"GET {_PREFIX}bank-imports",
        group="settlement",
        title_zh="银行流水导入批次列表",
    ),
    read_spec(
        "bank-import.get",
        "bank-import:read",
        BankImportBatchIdInput,
        BankImportOut,
        f"GET {_PREFIX}bank-imports/{{batch_id}}",
        group="settlement",
        title_zh="银行流水导入批次详情",
    ),
    # Cash journal & cash balance
    read_spec(
        "cash.overview",
        "cash:read",
        CashOverviewInput,
        CashOverviewOut,
        f"GET {_PREFIX}cash-overview",
        group="settlement",
        title_zh="公司资金收支概览",
    ),
    read_spec(
        "cash-journal.list",
        "cash:read",
        CashJournalListInput,
        paged_output(CashEntryPage),
        f"GET {_PREFIX}cash-journal",
        group="settlement",
        title_zh="资金日记账列表",
    ),
    read_spec(
        "cash-journal.summary",
        "cash:read",
        EmptyInput,
        CashJournalSummary,
        f"GET {_PREFIX}cash-journal/summary",
        group="settlement",
        title_zh="资金日记账待核对汇总",
    ),
    read_spec(
        "cash-journal.targets",
        "cash:read",
        CashTargetsInput,
        paged_output(CashTargetPage),
        f"GET {_PREFIX}cash-journal/targets",
        group="settlement",
        title_zh="资金日记账业务关联候选",
    ),
    read_spec(
        "cash-journal.get",
        "cash:read",
        CashEntryIdInput,
        CashEntryOut,
        f"GET {_PREFIX}cash-journal/{{entry_id}}",
        group="settlement",
        title_zh="资金日记账详情",
    ),
    read_spec(
        "cash-journal.review.preview",
        "cash:read",
        CashReviewPreviewCliInput,
        CashReviewPreviewOut,
        f"POST {_PREFIX}cash-journal/{{entry_id}}/review/preview",
        group="settlement",
        title_zh="历史资金日记账核对预览",
    ),
    read_spec(
        "cash-balance.get",
        "cash:read",
        DateRangeInput,
        CashBalanceOut,
        f"GET {_PREFIX}cash-balance",
        group="settlement",
        title_zh="公司总账余额总览",
    ),
    read_spec(
        "cash-balance.history",
        "cash:read",
        DateRangeInput,
        CashBalanceOut,
        f"GET {_PREFIX}cash-balance/history",
        group="settlement",
        title_zh="历史旧总账余额只读视图",
    ),
    read_spec(
        "cash-balance.opening.history",
        "cash:read",
        OffsetPageInput,
        paged_output(CashOpeningHistoryPage),
        f"GET {_PREFIX}cash-balance/opening/history",
        group="settlement",
        title_zh="公司总账期初历史",
    ),
    read_spec(
        "cash-balance.reconciliations.list",
        "cash:read",
        OffsetPageInput,
        paged_output(CashReconciliationPage),
        f"GET {_PREFIX}cash-balance/reconciliations",
        group="settlement",
        title_zh="公司总账核对历史",
    ),
    # Expense loan offsets
    read_spec(
        "expense-loan-offset.get",
        "expense-loan-offset:read",
        ExpenseIdInput,
        ExpenseLoanOffsetDetail,
        f"GET {_PREFIX}expense-loan-offsets/{{expense_id}}",
        group="settlement",
        title_zh="报销冲抵借款详情",
    ),
    read_spec(
        "expense-loan-offset.candidates",
        "expense-loan-offset:read",
        ExpenseCandidatesInput,
        paged_output(ExpenseLoanCandidatePage),
        f"GET {_PREFIX}expense-loan-offsets/{{expense_id}}/candidates",
        group="settlement",
        title_zh="报销可冲抵借款候选",
    ),
    # Billing applications & invoice matters
    read_spec(
        "billing-application.list",
        "billing-application:read",
        BillingApplicationListInput,
        paged_output(BillingApplicationPage),
        f"GET {_PREFIX}billing-applications",
        group="settlement",
        title_zh="PMO开票申请列表",
    ),
    read_spec(
        "billing-application.candidates",
        "billing-application:read",
        BillingApplicationCandidatesInput,
        paged_output(BillingApplicationCandidatePage),
        f"GET {_PREFIX}billing-applications/candidates",
        group="settlement",
        title_zh="可发起开票申请的验收候选",
    ),
    read_spec(
        "billing-application.get",
        "billing-application:read",
        BillingApplicationIdInput,
        BillingApplicationOut,
        f"GET {_PREFIX}billing-applications/{{application_id}}",
        group="settlement",
        title_zh="PMO开票申请详情",
    ),
    read_spec(
        "finance.billing-application.list",
        "billing-application:read",
        BillingApplicationListInput,
        paged_output(BillingApplicationPage),
        f"GET {_PREFIX}finance/billing-applications",
        group="settlement",
        title_zh="财务视角开票申请列表",
    ),
    read_spec(
        "finance.billing-application.get",
        "billing-application:read",
        BillingApplicationIdInput,
        BillingApplicationOut,
        f"GET {_PREFIX}finance/billing-applications/{{application_id}}",
        group="settlement",
        title_zh="财务视角开票申请详情",
    ),
    read_spec(
        "finance.billing-application.companies",
        "billing-application:read",
        BillingApplicationCompaniesInput,
        paged_output(CustomerCompanyPage),
        f"GET {_PREFIX}finance/billing-applications/{{application_id}}/companies",
        group="settlement",
        title_zh="开票申请可选客户公司主体",
    ),
    read_spec(
        "finance.invoice-matters.list",
        "billing-application:read",
        InvoiceMatterListInput,
        paged_output(InvoiceMatterPage),
        f"GET {_PREFIX}finance/invoice-matters",
        group="settlement",
        title_zh="财务待办开票事项列表",
    ),
    read_spec(
        "finance-group.list",
        "settlement:read",
        FinanceGroupListInput,
        paged_output(AcceptanceGroupPage),
        f"GET {_PREFIX}finance-groups",
        group="settlement",
        title_zh="财务验收组列表",
    ),
    read_spec(
        "finance-group.get",
        "settlement:read",
        FinanceGroupIdInput,
        AcceptanceGroupOut,
        f"GET {_PREFIX}finance-groups/{{group_id}}",
        group="settlement",
        title_zh="财务验收组详情",
    ),
    # Project-scoped finance read projections
    read_spec(
        "project.billing-application.get",
        "billing-application:read",
        ProjectBillingApplicationGetInput,
        BillingApplicationOut,
        f"GET {_PREFIX}projects/{{project_id}}/billing-applications/{{application_id}}",
        group="settlement",
        title_zh="项目视角开票申请详情",
    ),
    read_spec(
        "project.billing-requests.list",
        "settlement:read",
        ProjectBillingRequestsInput,
        paged_output(BillingRequestPage),
        f"GET {_PREFIX}projects/{{project_id}}/billing-requests",
        group="settlement",
        title_zh="项目视角开票请求列表",
    ),
    read_spec(
        "project.billing-requests.get",
        "settlement:read",
        ProjectBillingRequestGetInput,
        BillingRequestOut,
        f"GET {_PREFIX}projects/{{project_id}}/billing-requests/{{request_id}}",
        group="settlement",
        title_zh="项目视角开票请求详情",
    ),
    read_spec(
        "project.finance-group.list",
        "settlement:read",
        ProjectSearchPageInput,
        paged_output(AcceptanceGroupPage),
        f"GET {_PREFIX}projects/{{project_id}}/finance-groups",
        group="settlement",
        title_zh="项目视角财务验收组列表",
    ),
    read_spec(
        "project.finance-group.get",
        "settlement:read",
        ProjectFinanceGroupGetInput,
        AcceptanceGroupOut,
        f"GET {_PREFIX}projects/{{project_id}}/finance-groups/{{group_id}}",
        group="settlement",
        title_zh="项目视角财务验收组详情",
    ),
    read_spec(
        "project.invoice-matters.list",
        "billing-application:read",
        ProjectInvoiceMatterListInput,
        paged_output(InvoiceMatterPage),
        f"GET {_PREFIX}projects/{{project_id}}/invoice-matters",
        group="settlement",
        title_zh="项目视角开票事项列表",
    ),
    read_spec(
        "project.settlement.invoices",
        "settlement:read",
        ProjectSearchPageInput,
        paged_output(SettlementInvoicePage),
        f"GET {_PREFIX}projects/{{project_id}}/settlement/invoices",
        group="settlement",
        title_zh="项目视角发票列表",
    ),
    read_spec(
        "project.settlement.invoice-get",
        "settlement:read",
        ProjectSettlementInvoiceGetInput,
        SettlementInvoiceOut,
        f"GET {_PREFIX}projects/{{project_id}}/settlement/invoices/{{invoice_id}}",
        group="settlement",
        title_zh="项目视角发票详情",
    ),
    read_spec(
        "project.settlement.receipts",
        "settlement:read",
        ProjectSearchPageInput,
        paged_output(SettlementReceiptPage),
        f"GET {_PREFIX}projects/{{project_id}}/settlement/receipts",
        group="settlement",
        title_zh="项目视角回款列表",
    ),
    read_spec(
        "project.settlement.receipt-get",
        "settlement:read",
        ProjectSettlementReceiptGetInput,
        SettlementReceiptOut,
        f"GET {_PREFIX}projects/{{project_id}}/settlement/receipts/{{receipt_id}}",
        group="settlement",
        title_zh="项目视角回款详情",
    ),
    read_spec(
        "project.settlement.receivables",
        "settlement:read",
        ProjectSettlementReceivablesInput,
        paged_output(SettlementReceivablePage),
        f"GET {_PREFIX}projects/{{project_id}}/settlement/receivables",
        group="settlement",
        title_zh="项目视角应收款列表",
    ),
    # Settlement summaries, details, options & analytics
    read_spec(
        "settlement.invoice-options",
        "settlement:read",
        ProjectSearchPageInput,
        paged_output(SettlementInvoiceOptions),
        f"GET {_PREFIX}settlement/invoice-options",
        group="settlement",
        title_zh="项目可开票验收选项",
    ),
    read_spec(
        "settlement.allocation-options",
        "settlement:read",
        ProjectSearchPageInput,
        paged_output(SettlementAllocationOptions),
        f"GET {_PREFIX}settlement/allocation-options",
        group="settlement",
        title_zh="项目可分配应收选项",
    ),
    read_spec(
        "settlement.invoices.summary",
        "settlement:read",
        EmptyInput,
        SettlementInvoiceSummary,
        f"GET {_PREFIX}settlement/invoices/summary",
        group="settlement",
        title_zh="结算发票汇总",
    ),
    read_spec(
        "settlement.invoices.get",
        "settlement:read",
        InvoiceIdInput,
        SettlementInvoiceOut,
        f"GET {_PREFIX}settlement/invoices/{{invoice_id}}",
        group="settlement",
        title_zh="结算发票详情",
    ),
    read_spec(
        "settlement.receipts.summary",
        "settlement:read",
        EmptyInput,
        SettlementReceiptSummary,
        f"GET {_PREFIX}settlement/receipts/summary",
        group="settlement",
        title_zh="结算回款汇总",
    ),
    read_spec(
        "settlement.receipts.get",
        "settlement:read",
        ReceiptIdInput,
        SettlementReceiptOut,
        f"GET {_PREFIX}settlement/receipts/{{receipt_id}}",
        group="settlement",
        title_zh="结算回款详情",
    ),
    read_spec(
        "settlement.receivables.summary",
        "settlement:read",
        EmptyInput,
        SettlementReceivableSummary,
        f"GET {_PREFIX}settlement/receivables/summary",
        group="settlement",
        title_zh="应收账款汇总",
    ),
    read_spec(
        "settlement.receivables.aging",
        "settlement:read",
        EmptyInput,
        SettlementReceivableAging,
        f"GET {_PREFIX}settlement/receivables/aging",
        group="settlement",
        title_zh="应收账款账龄分布",
    ),
    read_spec(
        "settlement.billing-trend",
        "settlement:read",
        EmptyInput,
        SettlementBillingTrend,
        f"GET {_PREFIX}settlement/billing-trend",
        group="settlement",
        title_zh="近12月开票与回款趋势",
    ),
)

_DOWNLOAD_SPECS: tuple[OperationSpec, ...] = (
    download_spec(
        "bank-import.source.download",
        "bank-import:source:read",
        BankImportBatchIdInput,
        BinaryStreamOut,
        f"GET {_PREFIX}bank-imports/{{batch_id}}/source",
        group="settlement",
        title_zh="下载银行对账单原件",
        max_bytes=50_000_000,
    ),
)

_UPLOAD_SPECS: tuple[OperationSpec, ...] = (
    upload_spec(
        "bank-import.preview",
        "bank-import:write",
        BankImportPreviewInput,
        BankImportOut,
        f"POST {_PREFIX}bank-imports/preview",
        group="settlement",
        title_zh="上传并解析银行对账单预览",
        file_field="file",
        max_bytes=10_485_760,
    ),
)

_WRITE_SPECS: tuple[OperationSpec, ...] = (
    write_spec(
        "bank.create",
        "bank:write",
        BankInput,
        BankOut,
        f"POST {_PREFIX}banks",
        group="settlement",
        title_zh="新增银行",
    ),
    write_spec(
        "bank.update",
        "bank:write",
        BankUpdateInput,
        BankOut,
        f"PATCH {_PREFIX}banks/{{bank_id}}",
        group="settlement",
        title_zh="修改银行信息",
    ),
    write_spec(
        "bank-account.create",
        "bank-account:write",
        BankAccountInput,
        BankAccountOut,
        f"POST {_PREFIX}bank-accounts",
        group="settlement",
        title_zh="新增银行账户",
    ),
    write_spec(
        "billing-application.create",
        "billing-application:write",
        BillingApplicationCreate,
        BillingApplicationOut,
        f"POST {_PREFIX}billing-applications",
        group="settlement",
        title_zh="提交PMO开票申请",
        idempotency_key_schema=_SHORT_KEY_SCHEMA,
    ),
    write_spec(
        "billing-application.cancel",
        "billing-application:write",
        BillingApplicationCancelInput,
        BillingApplicationOut,
        f"POST {_PREFIX}billing-applications/{{application_id}}/cancel",
        group="settlement",
        title_zh="撤销PMO开票申请",
        idempotency_key_schema=_SHORT_KEY_SCHEMA,
    ),
)

_SENSITIVE_SPECS: tuple[OperationSpec, ...] = (
    # Billing application finance actions & invoice creation
    write_spec(
        "finance.billing-application.return",
        "billing-application:return",
        FinanceBillingApplicationActionInput,
        BillingApplicationOut,
        f"POST {_PREFIX}finance/billing-applications/{{application_id}}/return",
        group="settlement",
        title_zh="退回开票申请",
        confirmation_mode="session",
        domain_idempotency_parameter="idempotency_key",
        domain_idempotency_mapping="sha256-command-actor-key-v1",
    ),
    write_spec(
        "finance.billing-application.complete-zero",
        "billing-application:complete-zero",
        FinanceBillingApplicationActionInput,
        BillingApplicationOut,
        f"POST {_PREFIX}finance/billing-applications/{{application_id}}/complete-zero",
        group="settlement",
        title_zh="确认零额开票申请办结",
        confirmation_mode="session",
        domain_idempotency_parameter="idempotency_key",
        domain_idempotency_mapping="sha256-command-actor-key-v1",
    ),
    write_spec(
        "finance.billing-application.confirm-company",
        "billing-application:confirm-company",
        FinanceBillingApplicationConfirmCompanyInput,
        BillingApplicationOut,
        f"POST {_PREFIX}finance/billing-applications/{{application_id}}/confirm-company",
        group="settlement",
        title_zh="确认开票申请客户公司主体",
        confirmation_mode="session",
        domain_idempotency_parameter="idempotency_key",
        domain_idempotency_mapping="sha256-command-actor-key-v1",
    ),
    write_spec(
        "billing-application.invoice.create",
        "billing-application:invoice:create",
        BillingApplicationInvoiceCreateInput,
        SettlementInvoiceOut,
        f"POST {_PREFIX}settlement/invoices/from-billing-application",
        group="settlement",
        title_zh="按开票申请登记发票",
        confirmation_mode="session",
        domain_idempotency_parameter="idempotency_key",
        domain_idempotency_mapping="sha256-command-actor-key-v1",
    ),
    # Bank accounts, opening, reconciliations, attribution & transfers
    write_spec(
        "bank-account.update",
        "bank-account:manage",
        BankAccountUpdateInput,
        BankAccountOut,
        f"PATCH {_PREFIX}bank-accounts/{{account_id}}",
        group="settlement",
        title_zh="修改或停用银行账户",
        confirmation_mode="session",
    ),
    write_spec(
        "bank-account.opening",
        "bank-account:opening",
        BankAccountOpeningInput,
        BankAccountOut,
        f"POST {_PREFIX}bank-accounts/{{account_id}}/opening",
        group="settlement",
        title_zh="确认或更正银行账户期初余额",
        confirmation_mode="session",
        domain_idempotency_parameter="idempotency_key",
        domain_idempotency_mapping="sha256-command-actor-key-v1",
    ),
    write_spec(
        "bank-account.reconciliations.create",
        "bank-account:reconcile",
        BankAccountReconciliationInput,
        BankReconciliationOut,
        f"POST {_PREFIX}bank-accounts/{{account_id}}/reconciliations",
        group="settlement",
        title_zh="登记银行账户余额核对",
        confirmation_mode="session",
        domain_idempotency_parameter="idempotency_key",
        domain_idempotency_mapping="sha256-command-actor-key-v1",
    ),
    write_spec(
        "cash-journal.bank-account.assign",
        "cash:bank-account:assign",
        CashBankAccountAssignInput,
        CashEntryOut,
        f"POST {_PREFIX}cash-journal/{{entry_id}}/bank-account",
        group="settlement",
        title_zh="归属资金日记账银行账户",
        confirmation_mode="session",
        domain_idempotency_parameter="idempotency_key",
        domain_idempotency_mapping="sha256-command-actor-key-v1",
    ),
    write_spec(
        "bank-transfer.create",
        "bank-transfer:write",
        BankTransferCreateInput,
        BankTransferOut,
        f"POST {_PREFIX}bank-transfers",
        group="settlement",
        title_zh="配对银行内部转账",
        confirmation_mode="session",
        domain_idempotency_parameter="idempotency_key",
        domain_idempotency_mapping="sha256-command-actor-key-v1",
    ),
    write_spec(
        "bank-transfer.cancel",
        "bank-transfer:write",
        BankTransferCancelInput,
        BankTransferOut,
        f"POST {_PREFIX}bank-transfers/{{transfer_id}}/cancel",
        group="settlement",
        title_zh="撤销银行内部转账配对",
        confirmation_mode="session",
        domain_idempotency_parameter="idempotency_key",
        domain_idempotency_mapping="sha256-command-actor-key-v1",
    ),
    write_spec(
        "bank-transfer.intent.create",
        "bank-transfer:write",
        BankTransferIntentCreateInput,
        BankTransferIntentOut,
        f"POST {_PREFIX}bank-transfers/intents",
        group="settlement",
        title_zh="登记银行内部转账意向",
        confirmation_mode="session",
        domain_idempotency_parameter="idempotency_key",
        domain_idempotency_mapping="sha256-command-actor-key-v1",
    ),
    write_spec(
        "bank-transfer.intent.cancel",
        "bank-transfer:write",
        BankTransferIntentCancelInput,
        BankTransferIntentOut,
        f"POST {_PREFIX}bank-transfers/intents/{{intent_id}}/cancel",
        group="settlement",
        title_zh="取消银行内部转账意向",
        confirmation_mode="session",
        domain_idempotency_parameter="idempotency_key",
        domain_idempotency_mapping="sha256-command-actor-key-v1",
    ),
    # Bank import confirm & cancel
    write_spec(
        "bank-import.confirm",
        "bank-import:confirm",
        BankImportConfirmInput,
        BankImportOut,
        f"POST {_PREFIX}bank-imports/{{batch_id}}/confirm",
        group="settlement",
        title_zh="确认银行对账单入账与匹配",
        confirmation_mode="session",
        domain_idempotency_parameter="idempotency_key",
        domain_idempotency_mapping="sha256-command-actor-key-v1",
    ),
    write_spec(
        "bank-import.cancel",
        "bank-import:cancel",
        BankImportCancelInput,
        BankImportOut,
        f"POST {_PREFIX}bank-imports/{{batch_id}}/cancel",
        group="settlement",
        title_zh="撤销银行对账单导入批次",
        confirmation_mode="session",
        domain_idempotency_parameter="idempotency_key",
        domain_idempotency_mapping="sha256-command-actor-key-v1",
    ),
    # General cash journal mutations
    write_spec(
        "cash-journal.create",
        "cash:write",
        CliCashEntryCreateInput,
        CashEntryOut,
        f"POST {_PREFIX}cash-journal",
        group="settlement",
        title_zh="登记资金日记账（收支全类型）",
        confirmation_mode="session",
        domain_idempotency_parameter="idempotency_key",
        domain_idempotency_mapping="sha256-command-actor-key-v1",
    ),
    write_spec(
        "cash-journal.allocations.append",
        "cash:write",
        CliCashAllocationAppendInput,
        CashEntryOut,
        f"POST {_PREFIX}cash-journal/{{entry_id}}/allocations",
        group="settlement",
        title_zh="追加资金日记账业务关联",
        confirmation_mode="session",
        domain_idempotency_parameter="idempotency_key",
        domain_idempotency_mapping="sha256-command-actor-key-v1",
    ),
    write_spec(
        "cash-journal.allocation.change",
        "cash:adjust",
        CliCashAllocationChangeInput,
        CashEntryOut,
        f"PATCH {_PREFIX}cash-journal/{{entry_id}}/allocations/{{allocation_id}}",
        group="settlement",
        title_zh="更正资金支出关联分配",
        confirmation_mode="session",
        domain_idempotency_parameter="idempotency_key",
        domain_idempotency_mapping="sha256-command-actor-key-v1",
    ),
    write_spec(
        "cash-journal.allocation.unlink",
        "cash:adjust",
        CliCashAllocationUnlinkInput,
        CashEntryOut,
        f"POST {_PREFIX}cash-journal/{{entry_id}}/allocations/{{allocation_id}}/unlink",
        group="settlement",
        title_zh="解除资金支出关联分配",
        confirmation_mode="session",
        domain_idempotency_parameter="idempotency_key",
        domain_idempotency_mapping="sha256-command-actor-key-v1",
    ),
    write_spec(
        "cash-journal.refund",
        "cash:adjust",
        CliCashRefundInput,
        CashEntryOut,
        f"POST {_PREFIX}cash-journal/{{entry_id}}/refund",
        group="settlement",
        title_zh="办理资金退款或借款归还",
        confirmation_mode="session",
        domain_idempotency_parameter="idempotency_key",
        domain_idempotency_mapping="sha256-command-actor-key-v1",
    ),
    write_spec(
        "cash-journal.correct",
        "cash:adjust",
        CliCashCorrectionInput,
        CashEntryOut,
        f"POST {_PREFIX}cash-journal/{{entry_id}}/correct",
        group="settlement",
        title_zh="办理资金日记账原子更正",
        confirmation_mode="session",
        domain_idempotency_parameter="idempotency_key",
        domain_idempotency_mapping="sha256-command-actor-key-v1",
    ),
    write_spec(
        "cash-journal.review.confirm",
        "cash:write",
        CashReviewConfirmInput,
        CashEntryOut,
        f"POST {_PREFIX}cash-journal/{{entry_id}}/review/confirm",
        group="settlement",
        title_zh="确认历史资金日记账核对结论",
        confirmation_mode="session",
        domain_idempotency_parameter="idempotency_key",
        domain_idempotency_mapping="sha256-command-actor-key-v1",
    ),
    # Expense loan offsets
    write_spec(
        "expense-loan-offset.create",
        "expense-loan-offset:write",
        CliExpenseLoanOffsetCreateInput,
        ExpenseLoanOffsetDetail,
        f"POST {_PREFIX}expense-loan-offsets/{{expense_id}}",
        group="settlement",
        title_zh="登记报销冲抵借款",
        confirmation_mode="session",
        domain_idempotency_parameter="idempotency_key",
        domain_idempotency_mapping="sha256-command-actor-key-v1",
    ),
    write_spec(
        "expense-loan-offset.reverse",
        "expense-loan-offset:write",
        ExpenseLoanOffsetReverseInput,
        ExpenseLoanOffsetDetail,
        f"POST {_PREFIX}expense-loan-offsets/{{expense_id}}/{{offset_id}}/reverse",
        group="settlement",
        title_zh="冲销报销冲抵借款",
        confirmation_mode="session",
        domain_idempotency_parameter="idempotency_key",
        domain_idempotency_mapping="sha256-command-actor-key-v1",
    ),
)

_RETIRED_SPECS: tuple[OperationSpec, ...] = (
    OperationSpec(
        command_id="cash-balance.opening.preview",
        cli_path=("cash-balance", "opening", "preview"),
        scope="cash:legacy:write",
        input_schema=DisabledInput,
        output_schema=DisabledOut,
        http_reference=f"POST {_PREFIX}cash-balance/opening/preview",
        domain="annotation",
        group="settlement",
        title_zh="旧总账期初预览（已停用）",
        risk="write",
        availability="not_enabled",
        confirmation_mode="session",
        reason_code="BANK_ACCOUNT_OPENING_REQUIRED",
        reason="选定银行账户和版本，以 bank-account.opening 创建计划预览；仅查看时不要确认或执行。",
        replacement_commands=("bank-account.opening",),
    ),
    OperationSpec(
        command_id="cash-balance.opening.confirm",
        cli_path=("cash-balance", "opening", "confirm"),
        scope="cash:legacy:write",
        input_schema=DisabledInput,
        output_schema=DisabledOut,
        http_reference=f"POST {_PREFIX}cash-balance/opening/confirm",
        domain="annotation",
        group="settlement",
        title_zh="旧总账期初确认（已停用）",
        risk="write",
        availability="not_enabled",
        confirmation_mode="session",
        reason_code="BANK_ACCOUNT_OPENING_REQUIRED",
        reason="旧总账只读；请选定银行账户，按账户当前版本、期初日期、金额和凭据确认。",
        replacement_commands=("bank-account.opening",),
    ),
    OperationSpec(
        command_id="cash-balance.reconciliations.create",
        cli_path=("cash-balance", "reconciliations", "create"),
        scope="cash:legacy:write",
        input_schema=DisabledInput,
        output_schema=DisabledOut,
        http_reference=f"POST {_PREFIX}cash-balance/reconciliations",
        domain="annotation",
        group="settlement",
        title_zh="旧总账余额核对（已停用）",
        risk="write",
        availability="not_enabled",
        confirmation_mode="session",
        reason_code="BANK_ACCOUNT_RECONCILE_REQUIRED",
        reason="旧总账只读；按具体银行账户、对账日期、实际余额及账户当前版本登记余额核对。",
        replacement_commands=("bank-account.reconciliations.create",),
    ),
    OperationSpec(
        command_id="cash-journal.update",
        cli_path=("cash-journal", "update"),
        scope="cash:legacy:write",
        input_schema=DisabledInput,
        output_schema=DisabledOut,
        http_reference=f"PATCH {_PREFIX}cash-journal/{{entry_id}}",
        domain="annotation",
        group="settlement",
        title_zh="资金日记账整行更改（已停用）",
        risk="write",
        availability="not_enabled",
        confirmation_mode="session",
        reason_code="CASH_CORRECTION_REQUIRED",
        reason=(
            "不开放整行覆盖；按原流水 entry_id、当前版本、原因和凭据办理更正，"
            "需替换时明确提供 replacement。"
        ),
        replacement_commands=("cash-journal.correct",),
    ),
    OperationSpec(
        command_id="cash-journal.void",
        cli_path=("cash-journal", "void"),
        scope="cash:legacy:write",
        input_schema=DisabledInput,
        output_schema=DisabledOut,
        http_reference=f"POST {_PREFIX}cash-journal/{{entry_id}}/void",
        domain="annotation",
        group="settlement",
        title_zh="资金日记账独立作废（已停用）",
        risk="write",
        availability="not_enabled",
        confirmation_mode="session",
        reason_code="CASH_CORRECTION_REQUIRED",
        reason=(
            "不开放独立作废；按原流水 entry_id 和当前版本提交带原因及凭据的更正，"
            "不要另建一笔反向流水。"
        ),
        replacement_commands=("cash-journal.correct",),
    ),
)

ALL_SPECS: tuple[OperationSpec, ...] = (
    _READ_SPECS + _DOWNLOAD_SPECS + _UPLOAD_SPECS + _WRITE_SPECS + _SENSITIVE_SPECS + _RETIRED_SPECS
)
SPECS_BY_ID = {spec.command_id: spec for spec in ALL_SPECS}
READ_IDS = frozenset(spec.command_id for spec in _READ_SPECS)
DOWNLOAD_IDS = frozenset(spec.command_id for spec in _DOWNLOAD_SPECS)
UPLOAD_IDS = frozenset(spec.command_id for spec in _UPLOAD_SPECS)
WRITE_IDS = frozenset(spec.command_id for spec in _WRITE_SPECS)
SENSITIVE_IDS = frozenset(spec.command_id for spec in _SENSITIVE_SPECS)


def operations() -> tuple[OperationSpec, ...]:
    return ALL_SPECS


# ---------------------------------------------------------------------------
# Read Dispatch
# ---------------------------------------------------------------------------


@project_scoped_settlements()
def cli_read(actor, command_id: str, params: dict):
    from . import services

    if command_id == "bank.list":
        return with_pagination(services.banks(actor, **params), params)
    if command_id == "bank-account.list":
        return with_pagination(services.bank_accounts(actor, **params), params)
    if command_id == "bank-account.options":
        return with_pagination(services.bank_account_options(actor, **params), params)
    if command_id == "bank-account.get":
        return services.bank_account(actor, params["account_id"])
    if command_id == "bank-account.opening-history":
        return with_pagination(
            services.bank_opening_history(
                actor, params["account_id"], offset=params["offset"], limit=params["limit"]
            ),
            params,
        )
    if command_id == "bank-account.reconciliations.list":
        return with_pagination(
            services.bank_reconciliations(
                actor, params["account_id"], offset=params["offset"], limit=params["limit"]
            ),
            params,
        )
    if command_id == "bank.balances":
        return services.bank_balances(actor, **params)
    if command_id == "bank-transfer.candidates":
        return with_pagination(services.bank_transfer_candidates(actor, **params), params)
    if command_id == "bank-import.list":
        return with_pagination(services.bank_imports(actor, **params), params)
    if command_id == "bank-import.get":
        return services.bank_import_detail(actor, params["batch_id"])
    if command_id == "cash.overview":
        return services.cash_overview(actor, **params)
    if command_id == "cash-journal.list":
        return with_pagination(services.cash_entries(actor, **params), params)
    if command_id == "cash-journal.summary":
        return services.cash_summary(actor)
    if command_id == "cash-journal.targets":
        return with_pagination(services.cash_targets(actor, **params), params)
    if command_id == "cash-journal.get":
        return services.cash_entry(actor, params["entry_id"])
    if command_id == "cash-journal.review.preview":
        body = {k: v for k, v in params.items() if k != "entry_id"}
        return services.preview_cash_history(actor, params["entry_id"], body)
    if command_id == "cash-balance.get":
        return services.cash_balance(actor, **params)
    if command_id == "cash-balance.history":
        return services.legacy_cash_balance(actor, **params)
    if command_id == "cash-balance.opening.history":
        return with_pagination(services.cash_opening_history(actor, **params), params)
    if command_id == "cash-balance.reconciliations.list":
        return with_pagination(services.cash_reconciliations(actor, **params), params)
    if command_id == "expense-loan-offset.get":
        return services.expense_loan_offset_detail(actor, params["expense_id"])
    if command_id == "expense-loan-offset.candidates":
        return with_pagination(
            services.expense_loan_offset_candidates(
                actor, params["expense_id"], offset=params["offset"], limit=params["limit"]
            ),
            params,
        )
    if command_id == "billing-application.list":
        return with_pagination(services.billing_applications(actor, **params), params)
    if command_id == "billing-application.candidates":
        return with_pagination(services.billing_application_candidates(actor, **params), params)
    if command_id == "billing-application.get":
        return services.billing_application_detail(actor, params["application_id"])
    if command_id == "finance.billing-application.list":
        return with_pagination(services.billing_applications(actor, finance=True, **params), params)
    if command_id == "finance.billing-application.get":
        return services.billing_application_detail(actor, params["application_id"], finance=True)
    if command_id == "finance.billing-application.companies":
        return with_pagination(
            services.billing_application_companies(
                actor,
                params["application_id"],
                search=params["search"],
                offset=params["offset"],
                limit=params["limit"],
            ),
            params,
        )
    if command_id == "finance.invoice-matters.list":
        return with_pagination(services.invoice_matters(actor, **params), params)
    if command_id == "finance-group.list":
        return with_pagination(services.acceptance_groups(actor, finance=True, **params), params)
    if command_id == "finance-group.get":
        return services.acceptance_group_detail(actor, params["group_id"], finance=True)
    if command_id == "project.billing-application.get":
        return services.project_billing_application_detail(
            actor, params["project_id"], params["application_id"]
        )
    if command_id == "project.billing-requests.list":
        return with_pagination(
            services.project_billing_requests(
                actor,
                params["project_id"],
                search=params["search"],
                status=params["status"],
                offset=params["offset"],
                limit=params["limit"],
            ),
            params,
        )
    if command_id == "project.billing-requests.get":
        return services.project_billing_request_detail(
            actor, params["project_id"], params["request_id"]
        )
    if command_id == "project.finance-group.list":
        return with_pagination(
            services.project_finance_groups(
                actor,
                params["project_id"],
                search=params["search"],
                offset=params["offset"],
                limit=params["limit"],
            ),
            params,
        )
    if command_id == "project.finance-group.get":
        return services.project_finance_group_detail(
            actor, params["project_id"], params["group_id"]
        )
    if command_id == "project.invoice-matters.list":
        return with_pagination(
            services.invoice_matters(actor, project_read=True, **params),
            params,
        )
    if command_id == "project.settlement.invoices":
        return with_pagination(
            services.project_settlement_invoices(
                actor,
                params["project_id"],
                search=params["search"],
                offset=params["offset"],
                limit=params["limit"],
            ),
            params,
        )
    if command_id == "project.settlement.invoice-get":
        return services.project_settlement_invoice_detail(
            actor, params["project_id"], params["invoice_id"]
        )
    if command_id == "project.settlement.receipts":
        return with_pagination(
            services.project_settlement_receipts(
                actor,
                params["project_id"],
                search=params["search"],
                offset=params["offset"],
                limit=params["limit"],
            ),
            params,
        )
    if command_id == "project.settlement.receipt-get":
        return services.project_settlement_receipt_detail(
            actor, params["project_id"], params["receipt_id"]
        )
    if command_id == "project.settlement.receivables":
        return with_pagination(
            services.project_settlement_receivables(
                actor,
                params["project_id"],
                search=params["search"],
                outstanding_only=params["outstanding_only"],
                offset=params["offset"],
                limit=params["limit"],
            ),
            params,
        )
    if command_id == "settlement.invoice-options":
        return with_pagination(services.settlement_invoice_options(actor, **params), params)
    if command_id == "settlement.allocation-options":
        return with_pagination(services.settlement_allocation_options(actor, **params), params)
    if command_id == "settlement.invoices.summary":
        return services.settlement_invoice_summary(actor)
    if command_id == "settlement.invoices.get":
        return services.settlement_invoice_detail(actor, params["invoice_id"])
    if command_id == "settlement.receipts.summary":
        return services.settlement_receipt_summary(actor)
    if command_id == "settlement.receipts.get":
        return services.settlement_receipt_detail(actor, params["receipt_id"])
    if command_id == "settlement.receivables.summary":
        return services.settlement_receivable_summary(actor)
    if command_id == "settlement.receivables.aging":
        return services.settlement_receivable_aging(actor)
    if command_id == "settlement.billing-trend":
        return services.settlement_billing_trend(actor)
    raise ValueError(f"Unknown finance-extra read command: {command_id}")


# ---------------------------------------------------------------------------
# Download & Upload Dispatch
# ---------------------------------------------------------------------------


def cli_download_command(actor, command_id: str, params: dict):
    from . import services

    if command_id == "bank-import.source.download":
        return services.bank_import_source(actor, params["batch_id"])
    raise ValueError(f"Unknown finance-extra download command: {command_id}")


def cli_upload_command(
    actor,
    command_id: str,
    params: dict,
    *,
    idempotency_key: str,
    operation_revision: str,
    upload,
    grant_id,
    request_id,
):
    from . import services

    if command_id == "bank-import.preview":
        return services.bank_import_preview(
            actor,
            params["account_id"],
            upload,
            idempotency_key=idempotency_key,
        )
    raise ValueError(f"Unknown finance-extra upload command: {command_id}")


def cli_upload_command_result(actor, command_id: str, idempotency_key: str):
    from . import services
    from .models import BankImportOperation

    if command_id == "bank-import.preview":
        services.require_bank_action(actor, "import")
        op = BankImportOperation.objects.filter(
            actor=actor, idempotency_key=idempotency_key
        ).first()
        if op is None:
            return {"status": "NOT_OBSERVED"}
        return {
            "status": "SUCCEEDED",
            "result": services.bank_import_detail(actor, op.batch_id),
        }
    raise ValueError(f"Unknown finance-extra upload lookup: {command_id}")


# ---------------------------------------------------------------------------
# Ordinary Write Dispatch
# ---------------------------------------------------------------------------


def cli_write(actor, command_id: str, params: dict):
    from . import services

    if command_id == "bank.create":
        out = services.bank_create(actor, params)
        return {"bank_id": out["id"]}, out
    if command_id == "bank.update":
        bank_id = params["bank_id"]
        body = {k: v for k, v in params.items() if k != "bank_id"}
        out = services.bank_update(actor, bank_id, body)
        return {"bank_id": bank_id}, out
    if command_id == "bank-account.create":
        out = services.bank_account_create(actor, params)
        return {"account_id": out["id"]}, out
    if command_id == "billing-application.create":
        out = services.billing_application_create(actor, params)
        return {"application_id": out["id"]}, out
    if command_id == "billing-application.cancel":
        app_id = params["application_id"]
        body = {k: v for k, v in params.items() if k != "application_id"}
        out = services.billing_application_action(actor, app_id, body, action="CANCELLED")
        return {"application_id": app_id}, out
    raise ValueError(f"Unknown finance-extra write command: {command_id}")


def cli_write_result(actor, command_id: str, reference: dict):
    from . import services
    from .models import Bank
    from .use_cases.banking.accounts import bank_out

    if command_id in {"bank.create", "bank.update"}:
        services.require_bank_action(actor, "view")
        return bank_out(actor, get_object_or_404(Bank, pk=reference["bank_id"]))
    if command_id == "bank-account.create":
        return services.bank_account(actor, reference["account_id"])
    if command_id in {"billing-application.create", "billing-application.cancel"}:
        return services.billing_application_detail(actor, reference["application_id"])
    raise ValueError(f"Unknown finance-extra write result: {command_id}")


# ---------------------------------------------------------------------------
# Sensitive (Session-Confirmed) Preview / Prepare / Execute / Result
# ---------------------------------------------------------------------------


def _lock_cash_and_structure():
    from .use_cases.operations.cash_balance import lock_cash_book

    lock_structure_mutation()
    lock_cash_book()


def _cash_entry_snapshot(entry_id: int, *, lock: bool = False):
    from .models import CashJournalAllocation, CashJournalEntry

    qs = CashJournalEntry.objects.select_for_update() if lock else CashJournalEntry.objects
    entry = get_object_or_404(qs, pk=entry_id)
    allocs = list(
        CashJournalAllocation.objects.filter(entry_id=entry.pk, is_active=True)
        .order_by("pk")
        .values("id", "amount", "receivable_id", "finance_approval_id", "category", "object_key")
    )
    return entry, {
        "id": entry.pk,
        "version": entry.version,
        "status": entry.status,
        "inclusion_state": entry.inclusion_state,
        "bank_account_id": entry.bank_account_id,
        "business_date": entry.business_date,
        "income": str(entry.income),
        "expense": str(entry.expense),
        "allocations": allocs,
    }


def _authorize_billing_plan(actor, command_id, params, members, *, shows_amount):
    from .use_cases.billing_application_company import require_confirmation_access
    from .use_cases.billing_applications import require_application_access
    from .use_cases.finance_projection import require_payload

    require_application_access(actor, members, finance=True)
    if command_id == "finance.billing-application.confirm-company":
        require_confirmation_access(actor, members)
        return
    require_application_access(actor, members, operation="annotation.create_settlement_invoice")
    owners = {member.batch.project.pm_id for member in members}
    fields = ("amount",) if shows_amount else ()
    if command_id == "billing-application.invoice.create":
        require_payload(actor, "invoice", params, owners=owners, protocol=("application_id",))
    else:
        require_payload(actor, "invoice", {"reason": params["reason"]}, owners=owners)
    for owner in owners:
        require_finance_fields(actor, "invoice", fields, action="view", owner_person_id=owner)


@project_scoped_settlements()
def sensitive_preview(actor, command_id: str, params: dict, *, lock: bool = False):
    from . import services
    from .models import (
        BankAccount,
        BankImportBatch,
        BankTransfer,
        BankTransferIntent,
        BillingApplication,
        CashJournalAllocation,
        ExpenseLoanOffset,
    )
    from .use_cases import billing_applications
    from .use_cases.banking.access import require_bank_action
    from .use_cases.banking.transfers import transfer_access
    from .use_cases.operations.cash_adjustments import require_action as require_cash_action
    from .use_cases.operations.cash_queries import _authorize as authorize_cash

    spec = SPECS_BY_ID[command_id]
    validated_model = spec.input_schema.model_validate(params)
    canonical = validated_model.model_dump(mode="json", exclude_unset=True)

    # 1. Billing application finance actions & invoice creation
    if command_id in {
        "finance.billing-application.return",
        "finance.billing-application.complete-zero",
        "finance.billing-application.confirm-company",
        "billing-application.invoice.create",
    }:
        require_finance_workspace(actor)
        if lock:
            lock_structure_mutation()
        app_id = canonical["application_id"]
        if lock:
            app, members = billing_applications.lock_application(actor, app_id)
        else:
            app = get_object_or_404(BillingApplication, pk=app_id)
            members = billing_applications.application_members(app)
        shows_amount = command_id != "finance.billing-application.return"
        _authorize_billing_plan(actor, command_id, canonical, members, shows_amount=shows_amount)
        if app.version != canonical["version"] or app.status != "SUBMITTED":
            raise HttpError(409, "开票申请已变化、退回或已处理，请刷新")
        state = {
            "application_id": app.pk,
            "version": app.version,
            "status": app.status,
            "company_id": app.company_id,
            "company_confirmed": app.company_confirmed,
            "total_amount": str(app.total_amount),
            "members": [
                {"batch_id": m.batch_id, "target_amount": str(m.target_amount)} for m in members
            ],
        }
        impact = {
            "action": command_id,
            "application_id": app.pk,
            "version": app.version,
            "total_amount": str(app.total_amount) if shows_amount else None,
            "member_count": len(members),
            **{k: v for k, v in canonical.items() if k not in {"application_id", "version"}},
        }
        if command_id == "finance.billing-application.confirm-company":
            from .use_cases.billing_application_company import buyer_for_confirmation, buyer_values

            _, snapshot = buyer_for_confirmation(app, canonical["company_id"], lock=lock)
            state["selected_company"] = snapshot
            impact["buyer"] = buyer_values(snapshot)
        elif command_id == "finance.billing-application.complete-zero":
            billing_applications.validate_zero_application(app, members)
        elif command_id == "billing-application.invoice.create":
            from .use_cases.billing_application_invoices import (
                require_available_invoice,
                validate_invoice_application,
                validate_invoice_date,
            )

            validate_invoice_application(app, members, canonical["version"])
            validate_invoice_date(validated_model.issued_on)
            state["invoice_file"] = inspect_file_reference(
                actor,
                canonical["invoice_file_id"],
                project_id=members[0].batch.project_id,
                purpose="INVOICE",
                lock=lock,
            )
            require_available_invoice(validated_model.invoice_no, canonical["invoice_file_id"])
        return SensitivePreview(
            canonical,
            {"application_id": app.pk, "version": app.version, "facts_digest": facts_digest(state)},
            impact,
        )

    # 2. Bank accounts: update / opening / reconciliations
    if command_id in {
        "bank-account.update",
        "bank-account.opening",
        "bank-account.reconciliations.create",
    }:
        perm = (
            "manage"
            if command_id == "bank-account.update"
            else ("confirm_bank_opening" if command_id == "bank-account.opening" else "reconcile")
        )
        require_bank_action(actor, perm)
        if lock:
            _lock_cash_and_structure()
        account_id = canonical["account_id"]
        qs = BankAccount.objects.select_related("bank")
        account = get_object_or_404(qs.select_for_update() if lock else qs, pk=account_id)
        if account.version != canonical["version"]:
            raise HttpError(409, "银行账户已变更，请刷新")
        if command_id == "bank-account.update" and account.status == "CLOSED":
            raise HttpError(409, "已关闭账户不能修改")
        state = {
            "account_id": account.pk,
            "version": account.version,
            "status": account.status,
            "opening_version": account.opening_version,
            "opening_date": account.opening_date,
            "opening_amount": str(account.opening_amount),
        }
        return SensitivePreview(
            canonical,
            {
                "account_id": account.pk,
                "version": account.version,
                "facts_digest": facts_digest(state),
            },
            {
                "action": command_id,
                **{k: v for k, v in canonical.items() if k != "account_number"},
            },
        )

    # 3. Assign cash journal entry bank account
    if command_id == "cash-journal.bank-account.assign":
        require_bank_action(actor, "match")
        if lock:
            _lock_cash_and_structure()
        entry, snap = _cash_entry_snapshot(canonical["entry_id"], lock=lock)
        if entry.version != canonical["version"]:
            raise HttpError(409, "资金日记账已变更，请刷新")
        target = get_object_or_404(BankAccount, pk=canonical["account_id"])
        state = {**snap, "target_account_status": target.status}
        return SensitivePreview(
            canonical,
            {
                "entry_id": entry.pk,
                "version": entry.version,
                "facts_digest": facts_digest(state),
            },
            {
                "action": command_id,
                "entry_id": entry.pk,
                "bank_account_id": target.pk,
                "reason": canonical["reason"],
            },
        )

    # 4. Bank transfers & intents
    if command_id == "bank-transfer.create":
        transfer_access(actor)
        if lock:
            _lock_cash_and_structure()
        out_id, in_id = canonical["outgoing_entry_id"], canonical["incoming_entry_id"]
        if out_id == in_id:
            raise HttpError(422, "转出和转入不能为同一条日记账")
        first_id, second_id = sorted((out_id, in_id))
        e1, s1 = _cash_entry_snapshot(first_id, lock=lock)
        e2, s2 = _cash_entry_snapshot(second_id, lock=lock)
        entries = {e1.pk: e1, e2.pk: e2}
        if (
            entries[out_id].version != canonical["outgoing_version"]
            or entries[in_id].version != canonical["incoming_version"]
        ):
            raise HttpError(409, "关联资金流水已变更，请刷新")
        return SensitivePreview(
            canonical,
            {
                "outgoing_entry_id": out_id,
                "incoming_entry_id": in_id,
                "facts_digest": facts_digest({"first": s1, "second": s2}),
            },
            {"action": command_id, **canonical},
        )

    if command_id == "bank-transfer.cancel":
        transfer_access(actor)
        if lock:
            _lock_cash_and_structure()
        qs = BankTransfer.objects.select_for_update() if lock else BankTransfer.objects
        row = get_object_or_404(qs, pk=canonical["transfer_id"])
        if row.version != canonical["version"] or row.status != "ACTIVE":
            raise HttpError(409, "内部转账已变更或已撤销，请刷新")
        state = {"id": row.pk, "version": row.version, "status": row.status}
        return SensitivePreview(
            canonical,
            {"transfer_id": row.pk, "version": row.version, "facts_digest": facts_digest(state)},
            {"action": command_id, **canonical},
        )

    if command_id == "bank-transfer.intent.create":
        transfer_access(actor)
        if lock:
            _lock_cash_and_structure()
        entry, snap = _cash_entry_snapshot(canonical["entry_id"], lock=lock)
        if entry.version != canonical["entry_version"]:
            raise HttpError(409, "资金流水已变更，请刷新")
        target = get_object_or_404(BankAccount, pk=canonical["target_account_id"])
        state = {**snap, "target_account_id": target.pk, "target_status": target.status}
        return SensitivePreview(
            canonical,
            {"entry_id": entry.pk, "version": entry.version, "facts_digest": facts_digest(state)},
            {"action": command_id, **canonical},
        )

    if command_id == "bank-transfer.intent.cancel":
        transfer_access(actor)
        if lock:
            _lock_cash_and_structure()
        qs = BankTransferIntent.objects.select_for_update() if lock else BankTransferIntent.objects
        row = get_object_or_404(qs, pk=canonical["intent_id"])
        if row.version != canonical["version"] or row.status != "ACTIVE":
            raise HttpError(409, "内部转账意向已变更或已取消，请刷新")
        state = {"id": row.pk, "version": row.version, "status": row.status}
        return SensitivePreview(
            canonical,
            {"intent_id": row.pk, "version": row.version, "facts_digest": facts_digest(state)},
            {"action": command_id, **canonical},
        )

    # 5. Bank import confirm / cancel
    if command_id in {"bank-import.confirm", "bank-import.cancel"}:
        require_bank_action(actor, "import" if command_id == "bank-import.confirm" else "cancel")
        if lock:
            _lock_cash_and_structure()
        qs = BankImportBatch.objects.select_related("account__bank")
        batch = get_object_or_404(qs.select_for_update() if lock else qs, pk=canonical["batch_id"])
        if batch.version != canonical["version"]:
            raise HttpError(409, "导入批次已变更，请刷新")
        if command_id == "bank-import.confirm" and batch.status != "PREVIEW":
            raise HttpError(409, "导入批次不是待确认状态")
        if command_id == "bank-import.cancel" and batch.status == "CANCELLED":
            raise HttpError(409, "导入批次已撤销")
        rows = list(batch.rows.order_by("row_number").values("id", "status", "entry_id"))
        state = {
            "batch_id": batch.pk,
            "version": batch.version,
            "status": batch.status,
            "rows": rows,
        }
        impact = {
            "action": command_id,
            "batch_id": batch.pk,
            "bank_account_id": batch.account_id,
            "version": batch.version,
            "row_count": len(rows),
        }
        if command_id == "bank-import.confirm":
            impact["decision_count"] = len(canonical["decisions"])
        else:
            impact["reason"] = canonical["reason"]
        return SensitivePreview(
            canonical,
            {"batch_id": batch.pk, "version": batch.version, "facts_digest": facts_digest(state)},
            impact,
        )

    # 6. General cash journal mutations
    if command_id == "cash-journal.create":
        authorize_cash(actor, write=True, lock=lock, operation="create")
        if canonical.get("allocations"):
            authorize_cash(actor, write=True, operation="allocate")
        if lock:
            _lock_cash_and_structure()
        # Validate against domain CashEntryCreate with placeholder idempotency_key
        from .cash_schemas import CashEntryCreate

        CashEntryCreate.model_validate({**canonical, "idempotency_key": "cli-preview"})
        account_id = canonical.get("bank_account_id")
        account_state = None
        if account_id:
            acc = get_object_or_404(BankAccount, pk=account_id)
            account_state = {"id": acc.pk, "version": acc.version, "status": acc.status}
        state = {"account": account_state, "params": canonical}
        return SensitivePreview(
            canonical,
            {"bank_account_id": account_id, "facts_digest": facts_digest(state)},
            {
                "action": command_id,
                "business_date": canonical["business_date"],
                "purpose": canonical.get("purpose", "BUSINESS"),
                "income": canonical.get("income", "0.00"),
                "expense": canonical.get("expense", "0.00"),
                "bank_account_id": account_id,
                "summary": canonical["summary"],
            },
        )

    if command_id in {
        "cash-journal.allocations.append",
        "cash-journal.allocation.change",
        "cash-journal.allocation.unlink",
        "cash-journal.refund",
        "cash-journal.correct",
        "cash-journal.review.confirm",
    }:
        if command_id in {
            "cash-journal.allocations.append",
            "cash-journal.allocation.change",
            "cash-journal.allocation.unlink",
        }:
            authorize_cash(actor, write=True, lock=lock, operation="allocate")
        elif command_id == "cash-journal.refund":
            authorize_cash(actor, write=True, lock=lock, operation="create")
        elif command_id == "cash-journal.correct":
            require_cash_action(actor, "correct_cash_entry")
        else:
            require_cash_action(actor, "review_cash_history")
        if lock:
            _lock_cash_and_structure()
        entry, snap = _cash_entry_snapshot(canonical["entry_id"], lock=lock)
        if "version" in canonical and entry.version != canonical["version"]:
            raise HttpError(409, "资金日记账已变更，请刷新")
        if command_id in {"cash-journal.allocation.change", "cash-journal.allocation.unlink"}:
            alloc = get_object_or_404(
                CashJournalAllocation, pk=canonical["allocation_id"], entry=entry
            )
            if not alloc.is_active:
                raise HttpError(409, "原业务关联已失效，请刷新")
        extra_bindings = (
            {"preview_token_digest": facts_digest(canonical.get("preview_token", ""))}
            if command_id == "cash-journal.review.confirm"
            else {}
        )
        return SensitivePreview(
            canonical,
            {
                "entry_id": entry.pk,
                "version": entry.version,
                "facts_digest": facts_digest(snap),
                **extra_bindings,
            },
            {
                "action": command_id,
                "entry_id": entry.pk,
                "version": entry.version,
                **{
                    k: v
                    for k, v in canonical.items()
                    if k not in {"entry_id", "version", "preview_token"}
                },
            },
        )

    # 7. Expense loan offsets
    if command_id in {"expense-loan-offset.create", "expense-loan-offset.reverse"}:
        authorize_cash(actor, write=True, lock=lock, operation="allocate")
        if lock:
            _lock_cash_and_structure()
        detail = services.expense_loan_offset_detail(actor, canonical["expense_id"])
        if command_id == "expense-loan-offset.create" and not detail["can_create"]:
            raise HttpError(409, detail["blocked_reason"] or "当前报销不可冲抵借款")
        if command_id == "expense-loan-offset.reverse":
            if not detail["can_reverse"]:
                raise HttpError(409, detail["blocked_reason"] or "当前报销不可冲销抵扣")
            row = get_object_or_404(
                ExpenseLoanOffset,
                pk=canonical["offset_id"],
                expense_approval_id=canonical["expense_id"],
            )
            if row.reversed_at is not None:
                raise HttpError(409, "该抵扣记录已冲销")
        return SensitivePreview(
            canonical,
            {
                "expense_id": canonical["expense_id"],
                "facts_digest": facts_digest(detail),
            },
            {"action": command_id, **canonical},
        )

    raise ValueError(f"Unknown finance-extra sensitive command: {command_id}")


def sensitive_prepare(actor, command_id: str, params: dict):
    if command_id != "billing-application.invoice.create":
        return None
    from .models import BillingApplication
    from .use_cases import billing_applications

    normalized = BillingApplicationInvoiceCreateInput.model_validate(params).model_dump(mode="json")
    require_finance_workspace(actor)
    app = get_object_or_404(BillingApplication, pk=normalized["application_id"])
    members = billing_applications.application_members(app)
    billing_applications.require_application_access(actor, members, finance=True)
    if not members:
        raise HttpError(409, "开票申请缺少有效验收分项")
    return prepare_file_reference(
        actor,
        normalized["invoice_file_id"],
        project_id=members[0].batch.project_id,
        purpose="INVOICE",
    )


@project_scoped_settlements()
def sensitive_authorize_plan(actor, command_id: str, params: dict, bindings: dict, impact: dict):
    from . import services
    from .use_cases.banking.access import require_bank_action
    from .use_cases.banking.transfers import transfer_access
    from .use_cases.operations.cash_queries import _authorize as authorize_cash

    if command_id in {
        "finance.billing-application.return",
        "finance.billing-application.complete-zero",
        "finance.billing-application.confirm-company",
        "billing-application.invoice.create",
    }:
        from .models import BillingApplication
        from .use_cases.billing_applications import application_members

        app = get_object_or_404(BillingApplication, pk=params["application_id"])
        _authorize_billing_plan(
            actor,
            command_id,
            params,
            application_members(app),
            shows_amount=impact.get("total_amount") is not None,
        )
        return
    if command_id in {
        "bank-account.update",
        "bank-account.opening",
        "bank-account.reconciliations.create",
    }:
        return services.bank_account(actor, params["account_id"])
    if command_id in {
        "cash-journal.bank-account.assign",
        "cash-journal.allocations.append",
        "cash-journal.allocation.change",
        "cash-journal.allocation.unlink",
        "cash-journal.refund",
        "cash-journal.correct",
        "cash-journal.review.confirm",
    }:
        return services.cash_entry(actor, params["entry_id"])
    if command_id == "cash-journal.create":
        authorize_cash(actor)
        return {"ok": True}
    if command_id in {
        "bank-transfer.create",
        "bank-transfer.cancel",
        "bank-transfer.intent.create",
        "bank-transfer.intent.cancel",
    }:
        transfer_access(actor)
        return {"ok": True}
    if command_id == "bank-import.confirm":
        return services.bank_import_detail(actor, params["batch_id"])
    if command_id == "bank-import.cancel":
        require_bank_action(actor, "cancel")
        return {"batch_id": params["batch_id"]}
    if command_id in {"expense-loan-offset.create", "expense-loan-offset.reverse"}:
        return services.expense_loan_offset_detail(actor, params["expense_id"])
    require_bank_action(actor, "view")
    return {"ok": True}


@transaction.atomic
@project_scoped_settlements()
def sensitive_execute(actor, command_id: str, params: dict, *, key: str, prepared):
    from . import services

    spec = SPECS_BY_ID[command_id]
    data = spec.input_schema.model_validate(params).model_dump(mode="json", exclude_unset=True)
    dkey = _derived_key(command_id, actor.pk, key)

    if command_id == "finance.billing-application.return":
        app_id = data.pop("application_id")
        data["idempotency_key"] = dkey
        out = services.billing_application_action(actor, app_id, data, action="RETURNED")
        return {"application_id": app_id}, out
    if command_id == "finance.billing-application.complete-zero":
        app_id = data.pop("application_id")
        data["idempotency_key"] = dkey
        out = services.billing_application_action(actor, app_id, data, action="COMPLETED_ZERO")
        return {"application_id": app_id}, out
    if command_id == "finance.billing-application.confirm-company":
        app_id = data.pop("application_id")
        data["idempotency_key"] = dkey
        out = services.billing_application_confirm_company(actor, app_id, data)
        return {"application_id": app_id}, out
    if command_id == "billing-application.invoice.create":
        data["idempotency_key"] = dkey
        out = services.create_billing_application_invoice_prepared(actor, data, prepared=prepared)
        return {"invoice_id": out["id"]}, out
    if command_id == "bank-account.update":
        account_id = data.pop("account_id")
        out = services.bank_account_update(actor, account_id, data)
        return {"account_id": account_id}, out
    if command_id == "bank-account.opening":
        account_id = data.pop("account_id")
        data["idempotency_key"] = dkey
        out = services.bank_account_opening(actor, account_id, data)
        return {"account_id": account_id}, out
    if command_id == "bank-account.reconciliations.create":
        account_id = data.pop("account_id")
        data["idempotency_key"] = dkey
        out = services.bank_reconcile(actor, account_id, data)
        return {"account_id": account_id, "reconciliation_id": out["id"]}, out
    if command_id == "cash-journal.bank-account.assign":
        entry_id = data.pop("entry_id")
        data["idempotency_key"] = dkey
        out = services.assign_cash_bank_account(actor, entry_id, data)
        return {"entry_id": entry_id}, out
    if command_id == "bank-transfer.create":
        data["idempotency_key"] = dkey
        out = services.bank_transfer_create(actor, data)
        return {"transfer_id": out["id"]}, out
    if command_id == "bank-transfer.cancel":
        transfer_id = data.pop("transfer_id")
        data["idempotency_key"] = dkey
        out = services.bank_transfer_cancel(actor, transfer_id, data)
        return {"transfer_id": transfer_id}, out
    if command_id == "bank-transfer.intent.create":
        data["idempotency_key"] = dkey
        out = services.bank_transfer_intent_create(actor, data)
        return {"intent_id": out["id"]}, out
    if command_id == "bank-transfer.intent.cancel":
        intent_id = data.pop("intent_id")
        data["idempotency_key"] = dkey
        out = services.bank_transfer_intent_cancel(actor, intent_id, data)
        return {"intent_id": intent_id}, out
    if command_id == "bank-import.confirm":
        batch_id = data.pop("batch_id")
        data["idempotency_key"] = dkey
        out = services.bank_import_confirm(actor, batch_id, data)
        return {"batch_id": batch_id}, out
    if command_id == "bank-import.cancel":
        batch_id = data.pop("batch_id")
        data["idempotency_key"] = dkey
        out = services.bank_import_cancel(actor, batch_id, data)
        return {"batch_id": batch_id}, out
    if command_id == "cash-journal.create":
        data["idempotency_key"] = dkey
        out = services.cash_create_entry(actor, data)
        return {"entry_id": out["id"]}, out
    if command_id == "cash-journal.allocations.append":
        entry_id = data.pop("entry_id")
        data["idempotency_key"] = dkey
        out = services.cash_append_allocations(actor, entry_id, data)
        return {"entry_id": entry_id}, out
    if command_id == "cash-journal.allocation.change":
        entry_id = data.pop("entry_id")
        allocation_id = UUID(str(data.pop("allocation_id")))
        data["idempotency_key"] = dkey
        out = services.cash_change_allocation(actor, entry_id, allocation_id, data)
        return {"entry_id": entry_id}, out
    if command_id == "cash-journal.allocation.unlink":
        entry_id = data.pop("entry_id")
        allocation_id = UUID(str(data.pop("allocation_id")))
        data["idempotency_key"] = dkey
        out = services.cash_unlink_allocation(actor, entry_id, allocation_id, data)
        return {"entry_id": entry_id}, out
    if command_id == "cash-journal.refund":
        entry_id = data.pop("entry_id")
        data["idempotency_key"] = dkey
        out = services.cash_refund_entry(actor, entry_id, data)
        return {"entry_id": out["id"]}, out
    if command_id == "cash-journal.correct":
        entry_id = data.pop("entry_id")
        data["idempotency_key"] = dkey
        if data.get("replacement") is not None:
            data["replacement"] = {
                **data["replacement"],
                "idempotency_key": _derived_key(f"{command_id}.replacement", actor.pk, key),
            }
        out = services.cash_correct_entry(actor, entry_id, data)
        return {"entry_id": out["id"]}, out
    if command_id == "cash-journal.review.confirm":
        entry_id = data.pop("entry_id")
        data["idempotency_key"] = dkey
        out = services.confirm_cash_history(actor, entry_id, data)
        return {"entry_id": entry_id}, out
    if command_id == "expense-loan-offset.create":
        expense_id = data.pop("expense_id")
        data["idempotency_key"] = dkey
        out = services.expense_loan_offset_create(actor, expense_id, data)
        return {"expense_id": expense_id}, out
    if command_id == "expense-loan-offset.reverse":
        expense_id = data.pop("expense_id")
        offset_id = data.pop("offset_id")
        data["idempotency_key"] = dkey
        out = services.expense_loan_offset_reverse(actor, expense_id, offset_id, data)
        return {"expense_id": expense_id}, out
    raise ValueError(f"Unknown finance-extra sensitive execute: {command_id}")


@project_scoped_settlements()
def sensitive_result(actor, command_id: str, reference: dict):
    from . import services
    from .models import BankImportBatch, BankReconciliation, BankTransfer, BankTransferIntent
    from .use_cases.banking.access import require_bank_action
    from .use_cases.banking.balances import reconciliation_out
    from .use_cases.banking.transfers import intent_out, transfer_access, transfer_out

    if command_id in {
        "finance.billing-application.return",
        "finance.billing-application.complete-zero",
        "finance.billing-application.confirm-company",
    }:
        return services.billing_application_detail(actor, reference["application_id"], finance=True)
    if command_id == "billing-application.invoice.create":
        return services.settlement_invoice_detail(actor, reference["invoice_id"])
    if command_id in {"bank-account.update", "bank-account.opening"}:
        return services.bank_account(actor, reference["account_id"])
    if command_id == "bank-account.reconciliations.create":
        require_bank_action(actor, "view")
        row = get_object_or_404(
            BankReconciliation.objects.select_related("account"),
            pk=reference["reconciliation_id"],
            account_id=reference["account_id"],
        )
        return reconciliation_out(actor, row)
    if command_id in {
        "cash-journal.bank-account.assign",
        "cash-journal.create",
        "cash-journal.allocations.append",
        "cash-journal.allocation.change",
        "cash-journal.allocation.unlink",
        "cash-journal.refund",
        "cash-journal.correct",
        "cash-journal.review.confirm",
    }:
        return services.cash_entry(actor, reference["entry_id"])
    if command_id in {"bank-transfer.create", "bank-transfer.cancel"}:
        transfer_access(actor)
        return transfer_out(get_object_or_404(BankTransfer, pk=reference["transfer_id"]))
    if command_id in {"bank-transfer.intent.create", "bank-transfer.intent.cancel"}:
        fields = transfer_access(actor)
        row = get_object_or_404(
            BankTransferIntent.objects.select_related("entry__bank_account", "target_account"),
            pk=reference["intent_id"],
        )
        return intent_out(row, fields)
    if command_id == "bank-import.confirm":
        return services.bank_import_detail(actor, reference["batch_id"])
    if command_id == "bank-import.cancel":
        from .use_cases.bank_imports.service import batch_out

        require_bank_action(actor, "cancel")
        batch = get_object_or_404(
            BankImportBatch.objects.select_related("account__bank"), pk=reference["batch_id"]
        )
        return batch_out(actor, batch)
    if command_id in {"expense-loan-offset.create", "expense-loan-offset.reverse"}:
        return services.expense_loan_offset_detail(actor, reference["expense_id"])
    raise ValueError(f"Unknown finance-extra sensitive result: {command_id}")
