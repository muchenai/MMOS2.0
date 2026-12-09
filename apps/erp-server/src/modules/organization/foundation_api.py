from ninja import Router

from erp_server.business import ERRORS

from . import services
from .foundation_schemas import (
    DepartmentInitializationInput,
    DepartmentInitializationOut,
    DepartmentProfileInput,
    ManagerOption,
    PositionConfigurationOptions,
    PositionProfileInput,
    StructureDeleted,
    StructureDeleteInput,
)
from .schemas import OrganizationOut, PositionOut

router = Router(tags=["organization"])


@router.get(
    "position-configuration-options", response={200: PositionConfigurationOptions, **ERRORS}
)
def position_configuration_options(request, company_id: int):
    return services.position_configuration_options(request.auth, company_id=company_id)


@router.post("departments", response={200: OrganizationOut, **ERRORS})
def create_department(request, payload: DepartmentProfileInput):
    return services.save_department_profile(request.auth, payload.model_dump())


@router.put("departments/{object_id}", response={200: OrganizationOut, **ERRORS})
def update_department(request, object_id: int, payload: DepartmentProfileInput):
    return services.save_department_profile(
        request.auth, payload.model_dump(), department_id=object_id
    )


@router.delete("departments/{object_id}", response={200: StructureDeleted, **ERRORS})
def delete_department(request, object_id: int, payload: StructureDeleteInput):
    return services.delete_structure_resource(
        request.auth, payload.model_dump(), kind="department", object_id=object_id
    )


@router.post("positions", response={200: PositionOut, **ERRORS})
def create_position(request, payload: PositionProfileInput):
    return services.save_position_profile(request.auth, payload.model_dump())


@router.put("positions/{object_id}", response={200: PositionOut, **ERRORS})
def update_position(request, object_id: int, payload: PositionProfileInput):
    return services.save_position_profile(request.auth, payload.model_dump(), position_id=object_id)


@router.delete("positions/{object_id}", response={200: StructureDeleted, **ERRORS})
def delete_position(request, object_id: int, payload: StructureDeleteInput):
    return services.delete_structure_resource(
        request.auth, payload.model_dump(), kind="position", object_id=object_id
    )


@router.get("manager-options", response={200: list[ManagerOption], **ERRORS})
def manager_options(
    request,
    company_id: int,
    department_id: int | None = None,
    search: str = "",
    selected_user_id: int | None = None,
    selected_person_id: int | None = None,
):
    return services.manager_options(
        request.auth,
        company_id=company_id,
        department_id=department_id,
        search=search,
        selected_user_id=selected_user_id,
        selected_person_id=selected_person_id,
    )


@router.post("department-initialization", response={200: DepartmentInitializationOut, **ERRORS})
def department_initialization(request, payload: DepartmentInitializationInput):
    return services.initialize_department_structure(request.auth, **payload.model_dump())
