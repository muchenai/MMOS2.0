from uuid import UUID

from ninja import Router

from erp_server.business import ERRORS

from . import services
from .output_person_type_reclassification_schemas import (
    OutputPersonTypeApplyOut,
    OutputPersonTypeConfirmIn,
    OutputPersonTypePreviewIn,
    OutputPersonTypePreviewOut,
    OutputPersonTypeProjectListOut,
)
from .schemas import Limit, Offset

router = Router(tags=["output-person-types"])


@router.get(
    "/output-person-types/reclassification-projects",
    response={200: OutputPersonTypeProjectListOut, **ERRORS},
)
def output_person_type_reclassification_projects(
    request, search: str = "", offset: Offset = 0, limit: Limit = 20
):
    return services.output_person_type_reclassification_projects(
        request.auth, search=search, offset=offset, limit=limit
    )


@router.post(
    "/output-person-types/reclassifications/preview",
    response={200: OutputPersonTypePreviewOut, **ERRORS},
)
def preview_output_person_type_reclassification(request, payload: OutputPersonTypePreviewIn):
    return services.preview_output_person_type_reclassification(
        request.auth, **payload.model_dump()
    )


@router.post(
    "/output-person-types/reclassifications/{preview_id}/confirm",
    response={200: OutputPersonTypeApplyOut, **ERRORS},
)
def confirm_output_person_type_reclassification(
    request, preview_id: UUID, payload: OutputPersonTypeConfirmIn
):
    return services.confirm_output_person_type_reclassification(
        request.auth, preview_id, **payload.model_dump()
    )
