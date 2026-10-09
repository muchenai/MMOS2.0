from ninja import Router

from erp_server.business import ERRORS

from . import services
from .schemas import (
    DepartmentOption,
    OrganizationInput,
    OrganizationOut,
    OrganizationUpdateInput,
    PositionInput,
    PositionOut,
    PositionUpdateInput,
)

router = Router(tags=["organization"])


@router.get("departments", response={200: list[OrganizationOut], **ERRORS})
def departments(request):
    return services.list_organizations(request.auth)


@router.get("department-options", response={200: list[DepartmentOption], **ERRORS})
def department_options(request):
    return services.department_options(request.auth)


@router.post("departments", response={200: OrganizationOut, **ERRORS})
def create_department(request, payload: OrganizationInput):
    return services.save_organization(request.auth, payload.model_dump())


@router.patch("departments/{organization_id}", response={200: OrganizationOut, **ERRORS})
def update_department(request, organization_id: int, payload: OrganizationUpdateInput):
    return services.save_organization(
        request.auth, payload.model_dump(exclude_unset=True), organization_id
    )


@router.get("positions", response={200: list[PositionOut], **ERRORS})
def positions(request, organization_id: int | None = None):
    return services.list_positions(request.auth, organization_id)


@router.post("positions", response={200: PositionOut, **ERRORS})
def create_position(request, payload: PositionInput):
    return services.save_position(request.auth, payload.model_dump())


@router.patch("positions/{position_id}", response={200: PositionOut, **ERRORS})
def update_position(request, position_id: int, payload: PositionUpdateInput):
    return services.save_position(request.auth, payload.model_dump(exclude_unset=True), position_id)
