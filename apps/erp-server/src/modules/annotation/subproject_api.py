from typing import Literal

from ninja import Router

from erp_server.business import ERRORS

from . import services
from .schemas import InitiationApplicationOut, Limit, Offset, Options
from .subproject_schemas import (
    SubprojectAction,
    SubprojectDraftInput,
    SubprojectInheritanceOut,
    SubprojectParentPage,
    SubprojectReview,
    SubprojectWithdraw,
)

router = Router(tags=["subprojects"])


@router.get("subprojects/field-options/{kind}", response={200: Options, **ERRORS})
def field_options(
    request,
    kind: Literal["people", "customers"],
    search: str = "",
    offset: Offset = 0,
    limit: Limit = 50,
):
    return services.subproject_field_options(
        request.auth, kind, search=search, offset=offset, limit=limit
    )


@router.get("subprojects/parent-options", response={200: SubprojectParentPage, **ERRORS})
def parent_options(request, search: str = "", offset: Offset = 0, limit: Limit = 50):
    return services.subproject_parent_options(
        request.auth, dict(search=search, offset=offset, limit=limit)
    )


@router.get(
    "subprojects/parents/{parent_id}/inheritance",
    response={200: SubprojectInheritanceOut, **ERRORS},
)
def inheritance(request, parent_id: int):
    return services.subproject_inheritance(request.auth, parent_id)


@router.post("subprojects/applications", response={200: InitiationApplicationOut, **ERRORS})
def save_draft(request, payload: SubprojectDraftInput):
    return services.save_subproject_application(
        request.auth, payload.model_dump(exclude_unset=True)
    )


@router.post(
    "subprojects/applications/{application_id}/submit",
    response={200: InitiationApplicationOut, **ERRORS},
)
def submit_child(request, application_id: int, payload: SubprojectAction):
    return services.submit_subproject_application(
        request.auth, application_id, payload.model_dump()
    )


@router.post(
    "subprojects/applications/{application_id}/direct-initiate",
    response={200: InitiationApplicationOut, **ERRORS},
)
def direct_child(request, application_id: int, payload: SubprojectAction):
    return services.direct_initiate_subproject_application(
        request.auth, application_id, payload.model_dump()
    )


@router.post(
    "subprojects/applications/{application_id}/withdraw",
    response={200: InitiationApplicationOut, **ERRORS},
)
def withdraw_child(request, application_id: int, payload: SubprojectWithdraw):
    return services.withdraw_subproject_application(
        request.auth, application_id, payload.model_dump()
    )


@router.post(
    "subprojects/applications/{application_id}/review",
    response={200: InitiationApplicationOut, **ERRORS},
)
def review_child(request, application_id: int, payload: SubprojectReview):
    return services.review_subproject_application(
        request.auth, application_id, payload.model_dump()
    )
