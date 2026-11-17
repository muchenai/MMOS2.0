from ninja import Router

from erp_server.business import ERRORS, PositiveId

from . import services
from .customer_companies_schemas import (
    CustomerCompanyCreate,
    CustomerCompanyDeleteOut,
    CustomerCompanyOptions,
    CustomerCompanyOut,
    CustomerCompanyPage,
    CustomerCompanyUpdate,
    CustomerCompanyVersion,
)
from .schemas import Limit, Offset

router = Router(tags=["customer-companies"])


@router.get("/customer-companies", response={200: CustomerCompanyPage, **ERRORS})
def customer_companies(
    request,
    customer_id: PositiveId | None = None,
    search: str = "",
    offset: Offset = 0,
    limit: Limit = 50,
):
    return services.customer_companies(
        request.auth, customer_id=customer_id, search=search, offset=offset, limit=limit
    )


@router.post("/customer-companies", response={200: CustomerCompanyOut, **ERRORS})
def create_customer_company(request, payload: CustomerCompanyCreate):
    return services.save_customer_company(request.auth, payload.model_dump(exclude_unset=True))


@router.get("/customer-companies/{company_id}", response={200: CustomerCompanyOut, **ERRORS})
def customer_company_detail(request, company_id: PositiveId):
    return services.customer_company_detail(request.auth, company_id)


@router.patch("/customer-companies/{company_id}", response={200: CustomerCompanyOut, **ERRORS})
def update_customer_company(request, company_id: PositiveId, payload: CustomerCompanyUpdate):
    return services.save_customer_company(
        request.auth, payload.model_dump(exclude_unset=True), company_id=company_id
    )


@router.delete(
    "/customer-companies/{company_id}", response={200: CustomerCompanyDeleteOut, **ERRORS}
)
def delete_customer_company(request, company_id: PositiveId, payload: CustomerCompanyVersion):
    return services.delete_customer_company(request.auth, company_id, payload.model_dump())


@router.get("/customer-company-options", response={200: CustomerCompanyOptions, **ERRORS})
def customer_company_options(
    request,
    customer_id: PositiveId,
    application_id: PositiveId | None = None,
    project_id: PositiveId | None = None,
    for_application: bool = False,
    search: str = "",
    offset: Offset = 0,
    limit: Limit = 50,
):
    return services.customer_company_options(
        request.auth,
        customer_id=customer_id,
        application_id=application_id,
        project_id=project_id,
        for_application=for_application,
        search=search,
        offset=offset,
        limit=limit,
    )


@router.post(
    "/customer-companies/{company_id}/sync/retry", response={200: CustomerCompanyOut, **ERRORS}
)
def retry_company_finance_sync(request, company_id: PositiveId):
    return services.retry_company_finance_sync(request.auth, company_id)
