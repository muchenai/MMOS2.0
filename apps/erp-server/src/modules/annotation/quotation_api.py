from ninja import Router

from erp_server.business import ERRORS, PositiveId

from . import services
from .quotation_schemas import (
    QuotationContext,
    QuotationCreate,
    QuotationOut,
    QuotationPage,
    QuotationReview,
    QuotationSigningConfirm,
    QuotationStageFilter,
    QuotationSubmit,
    QuotationUpdate,
)
from .schemas import Limit, Offset

router = Router(tags=["annotation-quotations"])


@router.get("quotations", response={200: QuotationPage, **ERRORS})
def quotations(
    request,
    search: str = "",
    stage: QuotationStageFilter | None = None,
    offset: Offset = 0,
    limit: Limit = 50,
):
    return services.quotations(request.auth, search=search, stage=stage, offset=offset, limit=limit)


@router.get("projects/{project_id}/quotation-context", response={200: QuotationContext, **ERRORS})
def quotation_context(request, project_id: PositiveId):
    return services.quotation_context(request.auth, project_id)


@router.post("quotations", response={200: QuotationOut, **ERRORS})
def quotation_create(request, payload: QuotationCreate):
    return services.quotation_create(request.auth, payload.model_dump(exclude_unset=True))


@router.get("quotations/{quote_id}", response={200: QuotationOut, **ERRORS})
def quotation_detail(request, quote_id: PositiveId):
    return services.quotation_detail(request.auth, quote_id)


@router.patch("quotations/{quote_id}", response={200: QuotationOut, **ERRORS})
def quotation_update(request, quote_id: PositiveId, payload: QuotationUpdate):
    return services.quotation_update(request.auth, quote_id, payload.model_dump(exclude_unset=True))


@router.post("quotations/{quote_id}/submit", response={200: QuotationOut, **ERRORS})
def quotation_submit(request, quote_id: PositiveId, payload: QuotationSubmit):
    return services.quotation_submit(request.auth, quote_id, payload.model_dump())


@router.post("quotations/{quote_id}/review", response={200: QuotationOut, **ERRORS})
def quotation_review(request, quote_id: PositiveId, payload: QuotationReview):
    return services.quotation_review(request.auth, quote_id, payload.model_dump())


@router.post("quotations/{quote_id}/signing", response={200: QuotationOut, **ERRORS})
def confirm_quotation_signing(request, quote_id: PositiveId, payload: QuotationSigningConfirm):
    return services.confirm_quotation_signing(request.auth, quote_id, payload.model_dump())
