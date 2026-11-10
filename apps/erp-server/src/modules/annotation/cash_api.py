from datetime import date
from typing import Literal

from ninja import Router

from erp_server.business import ERRORS, PositiveId

from . import services
from .cash_schemas import (
    CashAllocationAppend,
    CashEntryCreate,
    CashEntryOut,
    CashEntryPage,
    CashEntryUpdate,
    CashEntryVoid,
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
    effective_only: bool = False,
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
        effective_only=effective_only,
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
