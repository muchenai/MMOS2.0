from ninja import Router

from erp_server.business import ERRORS, PositiveId

from . import services
from .billing_application_schemas import (
    BillingApplicationAction,
    BillingApplicationCandidatePage,
    BillingApplicationCreate,
    BillingApplicationOut,
    BillingApplicationPage,
    BillingApplicationStatus,
)
from .schemas import Limit, Offset

router = Router(tags=["annotation-billing-applications"])


@router.get(
    "billing-applications/candidates", response={200: BillingApplicationCandidatePage, **ERRORS}
)
def billing_application_candidates(
    request,
    customer_id: PositiveId | None = None,
    search: str = "",
    offset: Offset = 0,
    limit: Limit = 50,
):
    return services.billing_application_candidates(
        request.auth, customer_id=customer_id, search=search, offset=offset, limit=limit
    )


@router.get("billing-applications", response={200: BillingApplicationPage, **ERRORS})
def billing_application_list(
    request,
    status: BillingApplicationStatus | None = None,
    project_id: PositiveId | None = None,
    search: str = "",
    offset: Offset = 0,
    limit: Limit = 50,
):
    return services.billing_applications(
        request.auth,
        status=status,
        project_id=project_id,
        search=search,
        offset=offset,
        limit=limit,
    )


@router.post("billing-applications", response={200: BillingApplicationOut, **ERRORS})
def billing_application_create(request, payload: BillingApplicationCreate):
    return services.billing_application_create(request.auth, payload.model_dump())


@router.get(
    "billing-applications/{application_id}", response={200: BillingApplicationOut, **ERRORS}
)
def billing_application_detail(request, application_id: PositiveId):
    return services.billing_application_detail(request.auth, application_id)


@router.post(
    "billing-applications/{application_id}/cancel", response={200: BillingApplicationOut, **ERRORS}
)
def billing_application_cancel(
    request, application_id: PositiveId, payload: BillingApplicationAction
):
    return services.billing_application_action(
        request.auth, application_id, payload.model_dump(), action="CANCELLED"
    )


@router.get("finance/billing-applications", response={200: BillingApplicationPage, **ERRORS})
def finance_billing_application_list(
    request,
    status: BillingApplicationStatus | None = None,
    project_id: PositiveId | None = None,
    search: str = "",
    offset: Offset = 0,
    limit: Limit = 50,
):
    return services.billing_applications(
        request.auth,
        finance=True,
        status=status,
        project_id=project_id,
        search=search,
        offset=offset,
        limit=limit,
    )


@router.get(
    "finance/billing-applications/{application_id}", response={200: BillingApplicationOut, **ERRORS}
)
def finance_billing_application_detail(request, application_id: PositiveId):
    return services.billing_application_detail(request.auth, application_id, finance=True)


@router.post(
    "finance/billing-applications/{application_id}/return",
    response={200: BillingApplicationOut, **ERRORS},
)
def finance_billing_application_return(
    request, application_id: PositiveId, payload: BillingApplicationAction
):
    return services.billing_application_action(
        request.auth, application_id, payload.model_dump(), action="RETURNED"
    )


@router.post(
    "finance/billing-applications/{application_id}/complete-zero",
    response={200: BillingApplicationOut, **ERRORS},
)
def finance_billing_application_complete_zero(
    request, application_id: PositiveId, payload: BillingApplicationAction
):
    return services.billing_application_action(
        request.auth, application_id, payload.model_dump(), action="COMPLETED_ZERO"
    )
