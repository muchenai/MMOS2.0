from datetime import date
from typing import Literal
from uuid import UUID

from ninja import Router

from erp_server.business import ERRORS, PositiveId

from . import services
from .cash_adjustment_schemas import (
    CashCorrectionInput,
    CashReconciliationInput,
    CashReconciliationOut,
    CashReconciliationPage,
    CashRefundInput,
    CashReviewPreviewInput,
    CashReviewPreviewOut,
)
from .cash_balance_schemas import (
    CashBalanceOut,
    CashOpeningConfirmInput,
    CashOpeningHistoryPage,
    CashOpeningPreviewInput,
    CashOpeningPreviewOut,
)
from .cash_schemas import (
    CashAllocationAppend,
    CashAllocationChange,
    CashAllocationUnlink,
    CashEntryCreate,
    CashEntryOut,
    CashEntryPage,
    CashEntryUpdate,
    CashEntryVoid,
    CashJournalSummary,
    CashOverviewOut,
    CashTargetPage,
)
from .schemas import Limit, Offset

router = Router(tags=["annotation-cash"])


@router.get("cash-overview", response={200: CashOverviewOut, **ERRORS})
def overview(
    request,
    date_from: date | None = None,
    date_to: date | None = None,
    payer: str | None = None,
    grain: Literal["day", "month"] = "day",
):
    return services.cash_overview(
        request.auth, date_from=date_from, date_to=date_to, payer=payer, grain=grain
    )


@router.get("cash-journal", response={200: CashEntryPage, **ERRORS})
def entries(
    request,
    date_from: date | None = None,
    date_to: date | None = None,
    payer: str | None = None,
    direction: Literal["all", "income", "expense", "net"] = "all",
    category: str | None = None,
    inclusion_state: Literal["PENDING_REVIEW", "POSTED", "EXCLUDED"] | None = None,
    bank_account_id: int | None = None,
    bank_id: int | None = None,
    unassigned: bool = False,
    legacy_funds_kind: Literal["UNASSIGNED", "CASH", "PLATFORM"] | None = None,
    effective_only: bool = False,
    unallocated_only: bool = False,
    offset: Offset = 0,
    limit: Limit = 50,
):
    return services.cash_entries(
        request.auth,
        date_from=date_from,
        date_to=date_to,
        payer=payer,
        direction=direction,
        category=category,
        inclusion_state=inclusion_state,
        bank_account_id=bank_account_id,
        bank_id=bank_id,
        unassigned=unassigned,
        legacy_funds_kind=legacy_funds_kind,
        effective_only=effective_only,
        unallocated_only=unallocated_only,
        offset=offset,
        limit=limit,
    )


@router.post("cash-journal", response={200: CashEntryOut, **ERRORS})
def create(request, payload: CashEntryCreate):
    return services.cash_create_entry(request.auth, payload.model_dump(exclude_unset=True))


@router.get("cash-journal/targets", response={200: CashTargetPage, **ERRORS})
def targets(
    request,
    direction: Literal["income", "expense"],
    search: str = "",
    offset: Offset = 0,
    limit: Limit = 50,
):
    return services.cash_targets(
        request.auth, direction=direction, search=search, offset=offset, limit=limit
    )


@router.post("cash-journal/{entry_id}/allocations", response={200: CashEntryOut, **ERRORS})
def append_allocations(request, entry_id: PositiveId, payload: CashAllocationAppend):
    return services.cash_append_allocations(
        request.auth, entry_id, payload.model_dump(exclude_unset=True)
    )


@router.get("cash-journal/summary", response={200: CashJournalSummary, **ERRORS})
def summary(request):
    return services.cash_summary(request.auth)


@router.get("cash-journal/{entry_id}", response={200: CashEntryOut, **ERRORS})
def detail(request, entry_id: PositiveId):
    return services.cash_entry(request.auth, entry_id)


@router.patch("cash-journal/{entry_id}", response={200: CashEntryOut, **ERRORS})
def update(request, entry_id: PositiveId, payload: CashEntryUpdate):
    return services.cash_update_entry(
        request.auth, entry_id, payload.model_dump(exclude_unset=True)
    )


@router.post("cash-journal/{entry_id}/void", response={200: CashEntryOut, **ERRORS})
def void(request, entry_id: PositiveId, payload: CashEntryVoid):
    return services.cash_void_entry(request.auth, entry_id, payload.model_dump(exclude_unset=True))


@router.get("cash-balance", response={200: CashBalanceOut, **ERRORS})
def balance(request, date_from: date | None = None, date_to: date | None = None):
    return services.cash_balance(request.auth, date_from=date_from, date_to=date_to)


@router.get("cash-balance/history", response={200: CashBalanceOut, **ERRORS})
def legacy_balance(request, date_from: date | None = None, date_to: date | None = None):
    return services.legacy_cash_balance(request.auth, date_from=date_from, date_to=date_to)


@router.post("cash-balance/opening/preview", response={200: CashOpeningPreviewOut, **ERRORS})
def opening_preview(request, payload: CashOpeningPreviewInput):
    return services.preview_cash_opening(request.auth, payload.model_dump())


@router.post("cash-balance/opening/confirm", response={200: CashBalanceOut, **ERRORS})
def opening_confirm(request, payload: CashOpeningConfirmInput):
    return services.confirm_cash_opening(request.auth, payload.model_dump())


@router.get("cash-balance/opening/history", response={200: CashOpeningHistoryPage, **ERRORS})
def opening_history(request, offset: Offset = 0, limit: Limit = 50):
    return services.cash_opening_history(request.auth, offset=offset, limit=limit)


@router.post("cash-journal/{entry_id}/refund", response={200: CashEntryOut, **ERRORS})
def refund(request, entry_id: PositiveId, payload: CashRefundInput):
    return services.cash_refund_entry(request.auth, entry_id, payload.model_dump())


@router.post("cash-journal/{entry_id}/correct", response={200: CashEntryOut, **ERRORS})
def correct(request, entry_id: PositiveId, payload: CashCorrectionInput):
    return services.cash_correct_entry(
        request.auth, entry_id, payload.model_dump(exclude_unset=True)
    )


@router.post(
    "cash-journal/{entry_id}/review/preview", response={200: CashReviewPreviewOut, **ERRORS}
)
def history_preview(request, entry_id: PositiveId, payload: CashReviewPreviewInput):
    return services.preview_cash_history(request.auth, entry_id, payload.model_dump())


@router.post("cash-journal/{entry_id}/review/confirm", response={200: CashEntryOut, **ERRORS})
def history_confirm(request, entry_id: PositiveId, payload: CashOpeningConfirmInput):
    return services.confirm_cash_history(request.auth, entry_id, payload.model_dump())


@router.post("cash-balance/reconciliations", response={200: CashReconciliationOut, **ERRORS})
def reconciliation_create(request, payload: CashReconciliationInput):
    return services.cash_reconcile_balance(request.auth, payload.model_dump())


@router.get("cash-balance/reconciliations", response={200: CashReconciliationPage, **ERRORS})
def reconciliation_history(request, offset: Offset = 0, limit: Limit = 50):
    return services.cash_reconciliations(request.auth, offset=offset, limit=limit)


@router.patch(
    "cash-journal/{entry_id}/allocations/{allocation_id}", response={200: CashEntryOut, **ERRORS}
)
def change_allocation(
    request, entry_id: PositiveId, allocation_id: UUID, payload: CashAllocationChange
):
    return services.cash_change_allocation(
        request.auth, entry_id, allocation_id, payload.model_dump(exclude_unset=True)
    )


@router.post(
    "cash-journal/{entry_id}/allocations/{allocation_id}/unlink",
    response={200: CashEntryOut, **ERRORS},
)
def unlink_allocation(
    request, entry_id: PositiveId, allocation_id: UUID, payload: CashAllocationUnlink
):
    return services.cash_unlink_allocation(
        request.auth, entry_id, allocation_id, payload.model_dump(exclude_unset=True)
    )
