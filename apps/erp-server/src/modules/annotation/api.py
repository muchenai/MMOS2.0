from ninja import Router

from erp_server.business import ERRORS

from . import services
from .schemas import (
    Capabilities,
    CustomerInput,
    CustomerOut,
    CustomerPage,
    Limit,
    Offset,
    Options,
    ProjectCreate,
    ProjectHistory,
    ProjectOut,
    ProjectPage,
    ProjectUpdate,
    ReassignInput,
    RequirementInput,
    RequirementOut,
    RequirementPage,
    RequirementUpdate,
    VoidInput,
)

router = Router(tags=["annotation-projects"])


@router.get("capabilities", response={200: Capabilities, **ERRORS})
def capabilities(request):
    return services.capabilities(request.auth)


@router.get("customers", response={200: CustomerPage, **ERRORS})
def customers(request, search: str = "", offset: Offset = 0, limit: Limit = 50):
    return services.customers(request.auth, search=search, offset=offset, limit=limit)


@router.post("customers", response={200: CustomerOut, **ERRORS})
def create_customer(request, payload: CustomerInput):
    return services.save_customer(request.auth, payload.model_dump())


@router.patch("customers/{customer_id}", response={200: CustomerOut, **ERRORS})
def update_customer(request, customer_id: int, payload: CustomerInput):
    return services.save_customer(request.auth, payload.model_dump(), customer_id=customer_id)


@router.get("requirements", response={200: RequirementPage, **ERRORS})
def requirements(request, search: str = "", offset: Offset = 0, limit: Limit = 50):
    return services.requirements(request.auth, search=search, offset=offset, limit=limit)


@router.get("requirements/{requirement_id}", response={200: RequirementOut, **ERRORS})
def requirement_detail(request, requirement_id: int):
    return services.requirement_detail(request.auth, requirement_id)


@router.post("requirements", response={200: RequirementOut, **ERRORS})
def create_requirement(request, payload: RequirementInput):
    return services.save_requirement(request.auth, payload.model_dump())


@router.patch("requirements/{requirement_id}", response={200: RequirementOut, **ERRORS})
def update_requirement(request, requirement_id: int, payload: RequirementUpdate):
    return services.save_requirement(
        request.auth, payload.model_dump(), requirement_id=requirement_id
    )


@router.get("projects", response={200: ProjectPage, **ERRORS})
def projects(request, search: str = "", offset: Offset = 0, limit: Limit = 50):
    return services.projects(request.auth, search=search, offset=offset, limit=limit)


@router.post("projects", response={200: ProjectOut, **ERRORS})
def create_project(request, payload: ProjectCreate):
    return services.create_project(request.auth, payload.model_dump())


@router.get("projects/{project_id}", response={200: ProjectOut, **ERRORS})
def project_detail(request, project_id: int):
    return services.project_detail(request.auth, project_id)


@router.patch("projects/{project_id}", response={200: ProjectOut, **ERRORS})
def update_project(request, project_id: int, payload: ProjectUpdate):
    return services.update_project(request.auth, project_id, payload.model_dump(exclude_unset=True))


@router.get("projects/{project_id}/history", response={200: ProjectHistory, **ERRORS})
def project_history(request, project_id: int):
    return services.project_history(request.auth, project_id)


@router.post("projects/{project_id}/reassign", response={200: ProjectOut, **ERRORS})
def reassign_project(request, project_id: int, payload: ReassignInput):
    return services.reassign_project(request.auth, project_id, payload.model_dump())


@router.post("projects/{project_id}/void", response={200: ProjectOut, **ERRORS})
def void_project(request, project_id: int, payload: VoidInput):
    return services.void_project(request.auth, project_id, payload.model_dump())


@router.get("options/people", response={200: Options, **ERRORS})
def people_options(request, search: str = "", offset: Offset = 0, limit: Limit = 50):
    return services.options(request.auth, "people", search=search, offset=offset, limit=limit)


@router.get("options/customers", response={200: Options, **ERRORS})
def customer_options(request, search: str = "", offset: Offset = 0, limit: Limit = 50):
    return services.options(request.auth, "customers", search=search, offset=offset, limit=limit)


@router.get("options/parents", response={200: Options, **ERRORS})
def parent_options(request, search: str = "", offset: Offset = 0, limit: Limit = 50):
    return services.options(request.auth, "parents", search=search, offset=offset, limit=limit)
