from django.http import HttpResponse
from ninja import Router
from ninja.errors import HttpError

from erp_server.business import ERRORS
from modules.integration import services as integration
from modules.integration.dto.finance_approval_source import FinanceApprovalSourceError

from . import services
from .part_time_settlement_schemas import (
    PartTimeSettlementDetailOut,
    PartTimeSettlementLinePage,
    PartTimeSettlementPage,
    SettlementCandidate,
    SettlementConfirmationOut,
    SettlementIdentityOut,
    SettlementLinkInput,
    SettlementLinkOut,
    SettlementRefreshInput,
    SettlementRefreshOut,
    SettlementRemarkOut,
    SettlementVersionInput,
    SettlementVersionOut,
)
from .schemas import Limit, Offset

router = Router(tags=["part-time-settlements"])


@router.get("part-time-settlements", response={200: PartTimeSettlementPage, **ERRORS})
def records(
    request,
    search: str = "",
    approval_status: str | None = None,
    read_status: str | None = None,
    payment_status: str | None = None,
    attachment_status: str | None = None,
    offset: Offset = 0,
    limit: Limit = 20,
):
    return services.part_time_settlements(
        request.auth,
        search=search,
        approval_status=approval_status,
        read_status=read_status,
        payment_status=payment_status,
        attachment_status=attachment_status,
        offset=offset,
        limit=limit,
    )


@router.get("part-time-settlement-lines", response={200: PartTimeSettlementLinePage, **ERRORS})
def lines(
    request,
    record_id: int | None = None,
    attachment_occurrence: str | None = None,
    search: str = "",
    association_status: str | None = None,
    offset: Offset = 0,
    limit: Limit = 20,
):
    return services.part_time_settlement_lines(
        request.auth,
        record_id=record_id,
        attachment_occurrence=attachment_occurrence,
        search=search,
        association_status=association_status,
        offset=offset,
        limit=limit,
    )


@router.get(
    "part-time-settlements/{record_id}", response={200: PartTimeSettlementDetailOut, **ERRORS}
)
def detail(request, record_id: int):
    return services.part_time_settlement_detail(request.auth, record_id)


@router.get(
    "part-time-settlements/{record_id}/attachments/{attachment_index}",
    response={200: bytes, **ERRORS},
)
def attachment(request, record_id: int, attachment_index: int):
    return integration.part_time_settlement_attachment(request.auth, record_id, attachment_index)


@router.post("part-time-settlements/refresh", response={200: SettlementRefreshOut, **ERRORS})
def refresh(request, payload: SettlementRefreshInput):
    return integration.start_part_time_history_sync(request.auth, **payload.model_dump())


@router.post(
    "part-time-settlements/{record_id}/processing-retry",
    response={200: SettlementVersionOut, **ERRORS},
)
def retry_processing(request, record_id: int, payload: SettlementVersionInput):
    try:
        return integration.retry_part_time_processing(
            request.auth, record_id, **payload.model_dump()
        )
    except FinanceApprovalSourceError:
        raise HttpError(409, "来源不可处理") from None


@router.get(
    "part-time-settlement-lines/{line_id}/identity", response={200: SettlementIdentityOut, **ERRORS}
)
def identity(request, response: HttpResponse, line_id: int):
    response["Cache-Control"] = "no-store, private"
    return services.reveal_part_time_identity(request.auth, line_id)


@router.get(
    "part-time-settlement-history/{link_id}/confirmation",
    response={200: SettlementConfirmationOut, **ERRORS},
)
def confirmation(request, response: HttpResponse, link_id: int):
    response["Cache-Control"] = "no-store, private"
    return services.reveal_part_time_confirmation(request.auth, link_id)


@router.get(
    "part-time-settlement-lines/{line_id}/candidates",
    response={200: list[SettlementCandidate], **ERRORS},
)
def candidates(request, line_id: int):
    return services.part_time_settlement_candidates(request.auth, line_id)


@router.post(
    "part-time-settlement-lines/{line_id}/link", response={200: SettlementLinkOut, **ERRORS}
)
def link(request, line_id: int, payload: SettlementLinkInput):
    return services.link_part_time_settlement_person(request.auth, line_id, payload.model_dump())


@router.get(
    "part-time-settlement-lines/{line_id}/remark", response={200: SettlementRemarkOut, **ERRORS}
)
def remark(request, response: HttpResponse, line_id: int):
    response["Cache-Control"] = "no-store, private"
    return services.reveal_part_time_remark(request.auth, line_id)
