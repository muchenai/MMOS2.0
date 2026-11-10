from typing import Literal

from ninja import Router

from erp_server.business import ERRORS

from . import services
from .calendar_api import router as calendar_router
from .foundation_api import router as foundation_router
from .foundation_schemas import PositionProfileInput
from .location_api import router as location_router
from .schemas import (
    CompanyInput,
    CompanyOut,
    CompanyUpdateInput,
    DepartmentOption,
    OrganizationInput,
    OrganizationOut,
    OrganizationUpdateInput,
    PositionOut,
    PositionUpdateInput,
)
from .types import CompanyCommand, DepartmentCommand

router = Router(tags=["organization"])


@router.get("companies", response={200: list[CompanyOut], **ERRORS})
def companies(request):
    return services.list_companies(request.auth)


@router.post("companies", response={200: CompanyOut, **ERRORS})
def create_company(request, payload: CompanyInput):
    return services.save_company(request.auth, CompanyCommand(**payload.model_dump()))


@router.patch("companies/{company_id}", response={200: CompanyOut, **ERRORS})
def update_company(request, company_id: int, payload: CompanyUpdateInput):
    return services.update_company(
        request.auth, company_id, **payload.model_dump(exclude_unset=True)
    )


@router.get("departments", response={200: list[OrganizationOut], **ERRORS})
def departments(request):
    return services.list_organizations(request.auth)


@router.get("department-options", response={200: list[DepartmentOption], **ERRORS})
def department_options(
    request,
    operation: Literal["create_department", "reparent_department"] | None = None,
    department_id: int | None = None,
):
    return services.department_options(
        request.auth, operation=operation, department_id=department_id
    )


@router.post("departments", response={200: OrganizationOut, **ERRORS})
def create_department(request, payload: OrganizationInput):
    return services.save_department(request.auth, DepartmentCommand(**payload.model_dump()))


@router.patch("departments/{organization_id}", response={200: OrganizationOut, **ERRORS})
def update_department(request, organization_id: int, payload: OrganizationUpdateInput):
    return services.update_department(
        request.auth, organization_id, **payload.model_dump(exclude_unset=True)
    )


@router.get("positions", response={200: list[PositionOut], **ERRORS})
def positions(request):
    return services.list_positions(request.auth)


@router.post("positions", response={200: PositionOut, **ERRORS})
def create_position(request, payload: PositionProfileInput):
    # 旧POST路径也使用新校验，避免绕过部门和有效期要求创建新岗位。
    return services.save_position_profile(request.auth, payload.model_dump())


@router.patch("positions/{position_id}", response={200: PositionOut, **ERRORS})
def update_position(request, position_id: int, payload: PositionUpdateInput):
    return services.update_position(
        request.auth, position_id, **payload.model_dump(exclude_unset=True)
    )


router.add_router("calendar-days", calendar_router)
router.add_router("work-locations", location_router)

router.add_router("structure", foundation_router)
