from ninja import Router

from erp_server.business import ERRORS, PositiveId

from . import services
from .customer_contacts_schemas import (
    CustomerContactCapabilities,
    CustomerContactCreate,
    CustomerContactOptions,
    CustomerContactOut,
    CustomerContactPage,
    CustomerContactProjectPage,
    CustomerContactUpdate,
    CustomerProjectPage,
    CustomerVisitCreate,
    CustomerVisitHistoryPage,
    CustomerVisitLedger,
    CustomerVisitOut,
    CustomerVisitPage,
    CustomerVisitSummary,
    CustomerVisitUpdate,
    ProjectCompanyUpdate,
    ProjectCustomerHistoryPage,
    ProjectCustomerInformation,
    ProjectCustomerUpdate,
)
from .schemas import Limit, Offset

router = Router(tags=["customer-contacts"])


@router.get(
    "/customer-contacts/capabilities", response={200: CustomerContactCapabilities, **ERRORS}
)
def customer_contact_capabilities(request):
    return services.customer_contact_capabilities(request.auth)


@router.get("/customer-contacts", response={200: CustomerContactPage, **ERRORS})
def customer_contacts(
    request,
    customer_id: PositiveId | None = None,
    company_id: PositiveId | None = None,
    search: str = "",
    offset: Offset = 0,
    limit: Limit = 20,
):
    return services.customer_contacts(
        request.auth,
        customer_id=customer_id,
        company_id=company_id,
        search=search,
        offset=offset,
        limit=limit,
    )


@router.post("/customer-contacts", response={200: CustomerContactOut, **ERRORS})
def create_customer_contact(request, payload: CustomerContactCreate):
    return services.create_customer_contact(request.auth, payload.model_dump())


@router.get("/customer-contacts/{contact_id}", response={200: CustomerContactOut, **ERRORS})
def customer_contact_detail(request, contact_id: PositiveId):
    return services.customer_contact_detail(request.auth, contact_id)


@router.patch("/customer-contacts/{contact_id}", response={200: CustomerContactOut, **ERRORS})
def update_customer_contact(request, contact_id: PositiveId, payload: CustomerContactUpdate):
    return services.update_customer_contact(request.auth, contact_id, payload.model_dump())


@router.get(
    "/customer-contacts/{contact_id}/projects", response={200: CustomerContactProjectPage, **ERRORS}
)
def customer_contact_projects(
    request, contact_id: PositiveId, offset: Offset = 0, limit: Limit = 20
):
    return services.customer_contact_projects(request.auth, contact_id, offset=offset, limit=limit)


@router.get("/customer-contact-options", response={200: CustomerContactOptions, **ERRORS})
def customer_contact_options(
    request,
    customer_id: PositiveId,
    company_id: PositiveId,
    application_id: PositiveId | None = None,
    project_id: PositiveId | None = None,
    search: str = "",
    offset: Offset = 0,
    limit: Limit = 20,
):
    return services.customer_contact_options(
        request.auth,
        customer_id=customer_id,
        company_id=company_id,
        application_id=application_id,
        project_id=project_id,
        search=search,
        offset=offset,
        limit=limit,
    )


@router.get("/customer-projects", response={200: CustomerProjectPage, **ERRORS})
def customer_projects(
    request,
    customer_id: PositiveId,
    company_id: PositiveId | None = None,
    search: str = "",
    offset: Offset = 0,
    limit: Limit = 20,
):
    return services.customer_projects(
        request.auth,
        customer_id=customer_id,
        company_id=company_id,
        search=search,
        offset=offset,
        limit=limit,
    )


@router.get("/customer-visits", response={200: CustomerVisitLedger, **ERRORS})
def customer_visit_ledger(
    request,
    customer_id: PositiveId,
    company_id: PositiveId | None = None,
    offset: Offset = 0,
    limit: Limit = 20,
):
    return services.customer_visit_ledger(
        request.auth, customer_id, company_id=company_id, offset=offset, limit=limit
    )


@router.get("/customer-visit-contact-options", response={200: CustomerContactOptions, **ERRORS})
def customer_visit_contact_options(
    request,
    customer_id: PositiveId,
    company_id: PositiveId,
    search: str = "",
    offset: Offset = 0,
    limit: Limit = 20,
):
    return services.customer_visit_contact_options(
        request.auth, customer_id, company_id, search=search, offset=offset, limit=limit
    )


@router.get("/customer-contacts/{contact_id}/visits", response={200: CustomerVisitPage, **ERRORS})
def customer_visits(request, contact_id: PositiveId, offset: Offset = 0, limit: Limit = 20):
    return services.customer_visits(request.auth, contact_id, offset=offset, limit=limit)


@router.post("/customer-contacts/{contact_id}/visits", response={200: CustomerVisitOut, **ERRORS})
def create_customer_visit(
    request,
    contact_id: PositiveId,
    payload: CustomerVisitCreate,
    customer_id: PositiveId | None = None,
    company_id: PositiveId | None = None,
):
    return services.create_customer_visit(
        request.auth,
        contact_id,
        payload.model_dump(),
        customer_id=customer_id,
        company_id=company_id,
    )


@router.get(
    "/customer-contacts/{contact_id}/visit-summary", response={200: CustomerVisitSummary, **ERRORS}
)
def customer_visit_summary(request, contact_id: PositiveId):
    return services.customer_visit_summary(request.auth, contact_id)


@router.patch("/customer-visits/{visit_id}", response={200: CustomerVisitOut, **ERRORS})
def update_customer_visit(request, visit_id: PositiveId, payload: CustomerVisitUpdate):
    return services.update_customer_visit(request.auth, visit_id, payload.model_dump())


@router.get(
    "/customer-visits/{visit_id}/history", response={200: CustomerVisitHistoryPage, **ERRORS}
)
def customer_visit_history(request, visit_id: PositiveId, offset: Offset = 0, limit: Limit = 20):
    return services.customer_visit_history(request.auth, visit_id, offset=offset, limit=limit)


@router.get(
    "/projects/{project_id}/customer-information",
    response={200: ProjectCustomerInformation, **ERRORS},
)
def project_customer_information(request, project_id: PositiveId):
    return services.project_customer_information(request.auth, project_id)


@router.patch(
    "/projects/{project_id}/customer-information",
    response={200: ProjectCustomerInformation, **ERRORS},
)
def update_project_customer_information(
    request, project_id: PositiveId, payload: ProjectCustomerUpdate
):
    return services.update_project_customer_information(
        request.auth, project_id, payload.model_dump(exclude_unset=True)
    )


@router.get(
    "/projects/{project_id}/customer-information/history",
    response={200: ProjectCustomerHistoryPage, **ERRORS},
)
def project_customer_history(
    request, project_id: PositiveId, offset: Offset = 0, limit: Limit = 20
):
    return services.project_customer_history(request.auth, project_id, offset=offset, limit=limit)


@router.get("/projects/{project_id}/company", response={200: ProjectCustomerInformation, **ERRORS})
def project_company_information(request, project_id: PositiveId):
    return services.project_company_information(request.auth, project_id)


@router.patch(
    "/projects/{project_id}/company", response={200: ProjectCustomerInformation, **ERRORS}
)
def change_project_company(request, project_id: PositiveId, payload: ProjectCompanyUpdate):
    return services.change_project_company(request.auth, project_id, payload.model_dump())
