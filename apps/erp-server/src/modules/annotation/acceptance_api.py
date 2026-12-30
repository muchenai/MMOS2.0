from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from ninja import Router, Schema
from pydantic import Field

from erp_server.business import ERRORS, PositiveId
from modules.iam.types import FinanceFieldAccessMap

from . import services
from .acceptance_schemas import (
    AcceptanceAction,
    AcceptanceBatchApprove,
    AcceptanceBatchApproveOut,
    AcceptanceBatchPreview,
    AcceptanceBatchPreviewOut,
    AcceptanceCreate,
    AcceptanceGroupApprove,
    AcceptanceGroupOut,
    AcceptanceGroupPage,
    AcceptanceGroupRetry,
    AcceptanceOut,
    AcceptancePage,
    AcceptanceReview,
    AcceptanceTaxCorrection,
    AcceptanceUpdate,
    AcceptanceZeroComplete,
)
from .models.acceptance import AcceptanceStatus
from .schemas import Limit, Offset, Options
from .startup_schemas import InvoiceWorkMemberOut

router = Router(tags=["annotation-acceptances"])


@router.get("acceptances", response={200: AcceptancePage, **ERRORS})
def acceptance_list(
    request,
    search: str = "",
    project_id: PositiveId | None = None,
    status: AcceptanceStatus | None = None,
    stage: Literal["ALL", "REVIEW", "CHANGES", "ACCEPTED"] = "ALL",
    offset: Offset = 0,
    limit: Limit = 50,
):
    return services.acceptance_list(
        request.auth,
        search=search,
        project_id=project_id,
        status=status,
        stage=stage,
        offset=offset,
        limit=limit,
    )


@router.get("acceptances/project-options", response={200: Options, **ERRORS})
def acceptance_project_options(request, search: str = "", offset: Offset = 0, limit: Limit = 20):
    return services.acceptance_project_options(
        request.auth, search=search, offset=offset, limit=limit
    )


@router.post(
    "acceptances/batch-approve/preview", response={200: AcceptanceBatchPreviewOut, **ERRORS}
)
def acceptance_batch_preview(request, payload: AcceptanceBatchPreview):
    return services.acceptance_batch_preview(request.auth, payload.model_dump())


@router.post("acceptances/batch-approve", response={200: AcceptanceBatchApproveOut, **ERRORS})
def acceptance_batch_approve(request, payload: AcceptanceBatchApprove):
    return services.acceptance_batch_approve(request.auth, payload.model_dump())


@router.get("acceptances/{acceptance_id}", response={200: AcceptanceOut, **ERRORS})
def acceptance_detail(request, acceptance_id: PositiveId):
    return services.acceptance_detail(request.auth, acceptance_id)


@router.post("acceptances", response={200: AcceptanceOut, **ERRORS})
def acceptance_create(request, payload: AcceptanceCreate):
    return services.acceptance_create(request.auth, payload.model_dump())


@router.patch("acceptances/{acceptance_id}", response={200: AcceptanceOut, **ERRORS})
def acceptance_update(request, acceptance_id: PositiveId, payload: AcceptanceUpdate):
    return services.acceptance_update(request.auth, acceptance_id, payload.model_dump())


@router.post("acceptances/{acceptance_id}/submit", response={200: AcceptanceOut, **ERRORS})
def acceptance_submit(request, acceptance_id: PositiveId, payload: AcceptanceAction):
    return services.acceptance_submit(request.auth, acceptance_id, payload.model_dump())


@router.post("acceptances/{acceptance_id}/review", response={200: AcceptanceOut, **ERRORS})
def acceptance_review(request, acceptance_id: PositiveId, payload: AcceptanceReview):
    return services.acceptance_review(request.auth, acceptance_id, payload.model_dump())


@router.post("acceptances/{acceptance_id}/tax-corrections", response={200: AcceptanceOut, **ERRORS})
def acceptance_tax_correction(request, acceptance_id: PositiveId, payload: AcceptanceTaxCorrection):
    return services.correct_acceptance_tax(request.auth, acceptance_id, payload.model_dump())


@router.post("acceptances/{acceptance_id}/withdraw", response={200: AcceptanceOut, **ERRORS})
def acceptance_withdraw(request, acceptance_id: PositiveId, payload: AcceptanceAction):
    return services.acceptance_withdraw_v2(request.auth, acceptance_id, payload.model_dump())


@router.post("acceptances/{acceptance_id}/retry-billing", response={200: AcceptanceOut, **ERRORS})
def acceptance_retry_billing(request, acceptance_id: PositiveId, payload: AcceptanceAction):
    return services.acceptance_retry_billing_v2(request.auth, acceptance_id, payload.model_dump())


class BillingRequestOut(Schema):
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    invoice_facts: InvoiceWorkMemberOut | None = None
    current_target_amount: Decimal | None = None
    id: int
    batch_id: int | None = None
    project_id: int | None = None
    customer_id: int | None = None
    customer_name: str | None = None
    customer_full_name: str | None = None
    taxpayer_id: str | None = None
    invoice_project_name: str | None = None
    tax_classification_code: str | None = None
    payment_terms_days: int | None = None
    pm_name: str | None = None
    project_code: str | None = None
    project_name: str | None = None
    acceptance_no: str | None = None
    amount: Decimal | None = None
    is_final: bool | None = None
    period_start: date | None = None
    period_end: date | None = None
    approved_at: datetime | None = None
    evidence_file_id: int | None = None
    status: str | None = None
    invoice_status: str | None = None
    receipt_status: str | None = None
    can_complete_zero: bool
    created_at: datetime
    completed_at: datetime | None = None


class BillingRequestPage(Schema):
    field_access: FinanceFieldAccessMap = Field(default_factory=dict)
    count: int
    summary: dict[str, int]
    items: list[BillingRequestOut]


@router.get("billing-requests", response={200: BillingRequestPage, **ERRORS})
def billing_request_list(
    request,
    project_id: PositiveId | None = None,
    billing_request_id: PositiveId | None = None,
    offset: Offset = 0,
    limit: Limit = 50,
    search: str = "",
    status: Literal["PENDING", "COMPLETED"] | None = None,
):
    return services.billing_requests(
        request.auth,
        project_id=project_id,
        billing_request_id=billing_request_id,
        offset=offset,
        limit=limit,
        search=search,
        status=status,
    )


@router.post(
    "billing-requests/{request_id}/complete-zero", response={200: BillingRequestOut, **ERRORS}
)
def billing_request_complete_zero(request, request_id: PositiveId, payload: AcceptanceZeroComplete):
    return services.complete_zero_request(request.auth, request_id, payload.model_dump())


@router.get("acceptance-groups/candidates", response={200: AcceptancePage, **ERRORS})
def acceptance_group_candidates(
    request,
    customer_id: PositiveId | None = None,
    company_id: PositiveId | None = None,
    search: str = "",
    offset: Offset = 0,
    limit: Limit = 50,
):
    return services.acceptance_group_candidates(
        request.auth,
        customer_id=customer_id,
        company_id=company_id,
        search=search,
        offset=offset,
        limit=limit,
    )


@router.post("acceptance-groups/approve", response={200: AcceptanceGroupOut, **ERRORS})
def acceptance_group_approve(request, payload: AcceptanceGroupApprove):
    return services.approve_acceptance_group(request.auth, payload.model_dump())


@router.get("acceptance-groups", response={200: AcceptanceGroupPage, **ERRORS})
def acceptance_group_list(
    request,
    search: str = "",
    project_id: PositiveId | None = None,
    offset: Offset = 0,
    limit: Limit = 20,
):
    return services.acceptance_groups(
        request.auth, search=search, project_id=project_id, offset=offset, limit=limit
    )


@router.get("acceptance-groups/{group_id}", response={200: AcceptanceGroupOut, **ERRORS})
def acceptance_group_detail(request, group_id: PositiveId):
    return services.acceptance_group_detail(request.auth, group_id)


@router.post("acceptance-groups/{group_id}/retry", response={200: AcceptanceGroupOut, **ERRORS})
def acceptance_group_retry(request, group_id: PositiveId, payload: AcceptanceGroupRetry):
    return services.retry_acceptance_group_handoff(request.auth, group_id, payload.model_dump())


@router.get("finance-groups", response={200: AcceptanceGroupPage, **ERRORS})
def finance_group_list(
    request,
    search: str = "",
    project_id: PositiveId | None = None,
    offset: Offset = 0,
    limit: Limit = 20,
):
    return services.acceptance_groups(
        request.auth, finance=True, search=search, project_id=project_id, offset=offset, limit=limit
    )


@router.get("finance-groups/{group_id}", response={200: AcceptanceGroupOut, **ERRORS})
def finance_group_detail(request, group_id: PositiveId):
    return services.acceptance_group_detail(request.auth, group_id, finance=True)


@router.post(
    "finance-groups/{group_id}/complete-zero", response={200: AcceptanceGroupOut, **ERRORS}
)
def finance_group_complete_zero(request, group_id: PositiveId, payload: AcceptanceZeroComplete):
    return services.complete_zero_acceptance_group(request.auth, group_id, payload.model_dump())


@router.get("projects/{project_id}/billing-requests", response={200: BillingRequestPage, **ERRORS})
def project_billing_requests(
    request,
    project_id: PositiveId,
    search: str = "",
    status: Literal["PENDING", "COMPLETED"] | None = None,
    offset: Offset = 0,
    limit: Limit = 50,
):
    from .settlement_api import _project_query

    _project_query(request, ("search", "status", "offset", "limit"))
    return services.project_billing_requests(
        request.auth, project_id, search=search, status=status, offset=offset, limit=limit
    )


@router.get(
    "projects/{project_id}/billing-requests/{request_id}",
    response={200: BillingRequestOut, **ERRORS},
)
def project_billing_request_detail(request, project_id: PositiveId, request_id: PositiveId):
    from .settlement_api import _project_query

    _project_query(request, ())
    return services.project_billing_request_detail(request.auth, project_id, request_id)


@router.get("projects/{project_id}/finance-groups", response={200: AcceptanceGroupPage, **ERRORS})
def project_finance_groups(
    request, project_id: PositiveId, search: str = "", offset: Offset = 0, limit: Limit = 50
):
    from .settlement_api import _project_query

    _project_query(request, ("search", "offset", "limit"))
    return services.project_finance_groups(
        request.auth, project_id, search=search, offset=offset, limit=limit
    )


@router.get(
    "projects/{project_id}/finance-groups/{group_id}", response={200: AcceptanceGroupOut, **ERRORS}
)
def project_finance_group_detail(request, project_id: PositiveId, group_id: PositiveId):
    from .settlement_api import _project_query

    _project_query(request, ())
    return services.project_finance_group_detail(request.auth, project_id, group_id)
