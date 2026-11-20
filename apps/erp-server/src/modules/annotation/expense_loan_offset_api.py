from ninja import Router

from erp_server.business import ERRORS, PositiveId

from . import services
from .expense_loan_offset_schemas import (
    ExpenseLoanCandidatePage,
    ExpenseLoanOffsetCreate,
    ExpenseLoanOffsetDetail,
    ExpenseLoanOffsetReverse,
)
from .schemas import Limit, Offset

router = Router(tags=["expense-loan-offsets"])


@router.get("expense-loan-offsets/{expense_id}", response={200: ExpenseLoanOffsetDetail, **ERRORS})
def detail(request, expense_id: PositiveId):
    return services.expense_loan_offset_detail(request.auth, expense_id)


@router.get(
    "expense-loan-offsets/{expense_id}/candidates",
    response={200: ExpenseLoanCandidatePage, **ERRORS},
)
def candidates(request, expense_id: PositiveId, offset: Offset = 0, limit: Limit = 50):
    return services.expense_loan_offset_candidates(
        request.auth, expense_id, offset=offset, limit=limit
    )


@router.post("expense-loan-offsets/{expense_id}", response={200: ExpenseLoanOffsetDetail, **ERRORS})
def create(request, expense_id: PositiveId, payload: ExpenseLoanOffsetCreate):
    return services.expense_loan_offset_create(request.auth, expense_id, payload.model_dump())


@router.post(
    "expense-loan-offsets/{expense_id}/{offset_id}/reverse",
    response={200: ExpenseLoanOffsetDetail, **ERRORS},
)
def reverse(
    request, expense_id: PositiveId, offset_id: PositiveId, payload: ExpenseLoanOffsetReverse
):
    return services.expense_loan_offset_reverse(
        request.auth, expense_id, offset_id, payload.model_dump()
    )
