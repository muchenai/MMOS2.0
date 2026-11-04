from ninja import Router

from erp_server.business import ERRORS, PositiveId

from . import services
from .output_person_types_schemas import (
    OutputPersonTypeCreateIn,
    OutputPersonTypeListOut,
    OutputPersonTypeOut,
    OutputPersonTypeUpdateIn,
)
from .schemas import Limit, Offset

router = Router(tags=["output-person-types"])


@router.get("/output-person-types", response={200: OutputPersonTypeListOut, **ERRORS})
def list_output_person_types(
    request, search: str = "", status: str = "", offset: Offset = 0, limit: Limit = 20
):
    return services.list_output_person_types(
        request.auth, search=search, status=status, offset=offset, limit=limit
    )


@router.post("/output-person-types", response={200: OutputPersonTypeOut, **ERRORS})
def create_output_person_type(request, payload: OutputPersonTypeCreateIn):
    return services.create_output_person_type(request.auth, **payload.model_dump())


@router.patch("/output-person-types/{type_id}", response={200: OutputPersonTypeOut, **ERRORS})
def update_output_person_type(request, type_id: PositiveId, payload: OutputPersonTypeUpdateIn):
    return services.update_output_person_type(request.auth, type_id, **payload.model_dump())
