from ninja import Router

from erp_server.business import ERRORS, PositiveId

from . import services
from .quotation_amendment_schemas import (
    FinanceQuotationAdjustmentOut,
    QuotationAdjustmentPage,
    QuotationAdjustmentResolutionContext,
    QuotationAdjustmentResolve,
    QuotationAmendmentContext,
    QuotationAmendmentOut,
    QuotationAmendmentPage,
    QuotationAmendmentPreview,
    QuotationAmendmentPreviewInput,
    QuotationAmendmentReview,
    QuotationAmendmentSubmit,
    QuotationAmendmentWithdraw,
    QuotationHistoryCandidatePage,
)
from .schemas import Limit, Offset

router = Router(tags=["annotation-quotation-amendments"])


@router.get(
    "quotation-adjustments/{adjustment_id}/resolution-context",
    response={200: QuotationAdjustmentResolutionContext, **ERRORS},
)
def quotation_adjustment_resolution_context(
    request, adjustment_id: PositiveId, search: str = "", offset: Offset = 0, limit: Limit = 50
):
    return services.quotation_adjustment_resolution_context(
        request.auth, adjustment_id, search=search, offset=offset, limit=limit
    )


@router.get(
    "projects/{project_id}/quotation-amendment-context",
    response={200: QuotationAmendmentContext, **ERRORS},
)
def quotation_amendment_context(request, project_id: PositiveId):
    return services.quotation_amendment_context(request.auth, project_id)


@router.get(
    "projects/{project_id}/quotation-history-candidates",
    response={200: QuotationHistoryCandidatePage, **ERRORS},
)
def quotation_history_candidates(
    request, project_id: PositiveId, offset: Offset = 0, limit: Limit = 50
):
    return services.quotation_history_candidates(
        request.auth, project_id, offset=offset, limit=limit
    )


@router.get(
    "projects/{project_id}/quotation-amendments", response={200: QuotationAmendmentPage, **ERRORS}
)
def quotation_amendments(request, project_id: PositiveId, offset: Offset = 0, limit: Limit = 50):
    return services.quotation_amendments(request.auth, project_id, offset=offset, limit=limit)


@router.post(
    "projects/{project_id}/quotation-amendments/preview",
    response={200: QuotationAmendmentPreview, **ERRORS},
)
def quotation_amendment_preview(
    request, project_id: PositiveId, payload: QuotationAmendmentPreviewInput
):
    return services.quotation_amendment_preview(request.auth, project_id, payload.model_dump())


@router.post(
    "projects/{project_id}/quotation-amendments", response={200: QuotationAmendmentOut, **ERRORS}
)
def quotation_amendment_submit(request, project_id: PositiveId, payload: QuotationAmendmentSubmit):
    return services.quotation_amendment_submit(request.auth, project_id, payload.model_dump())


@router.get("quotation-amendments/{amendment_id}", response={200: QuotationAmendmentOut, **ERRORS})
def quotation_amendment_detail(request, amendment_id: PositiveId):
    return services.quotation_amendment_detail(request.auth, amendment_id)


@router.post(
    "quotation-amendments/{amendment_id}/review", response={200: QuotationAmendmentOut, **ERRORS}
)
def quotation_amendment_review(
    request, amendment_id: PositiveId, payload: QuotationAmendmentReview
):
    return services.quotation_amendment_review(request.auth, amendment_id, payload.model_dump())


@router.post(
    "quotation-amendments/{amendment_id}/withdraw", response={200: QuotationAmendmentOut, **ERRORS}
)
def quotation_amendment_withdraw(
    request, amendment_id: PositiveId, payload: QuotationAmendmentWithdraw
):
    return services.quotation_amendment_withdraw(request.auth, amendment_id, payload.model_dump())


@router.get(
    "projects/{project_id}/quotation-adjustments", response={200: QuotationAdjustmentPage, **ERRORS}
)
def quotation_adjustments(request, project_id: PositiveId, offset: Offset = 0, limit: Limit = 50):
    return services.quotation_adjustments(request.auth, project_id, offset=offset, limit=limit)


@router.post(
    "quotation-adjustments/{adjustment_id}/resolve",
    response={200: FinanceQuotationAdjustmentOut, **ERRORS},
)
def quotation_adjustment_resolve(
    request, adjustment_id: PositiveId, payload: QuotationAdjustmentResolve
):
    return services.quotation_adjustment_resolve(request.auth, adjustment_id, payload.model_dump())
