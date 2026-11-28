from ninja import Router

from erp_server.business import ERRORS, PositiveId

from . import services
from .external_people_schemas import (
    ExternalPeoplePage,
    ExternalPeopleReconcileCapabilities,
    ExternalPeopleReconcileInput,
    ExternalPeopleReconcileOut,
    ExternalPersonDetail,
    ExternalPersonFactPage,
    ExternalPersonLink,
    ExternalPersonSplit,
    ExternalPersonVerify,
    ExternalProjectConflictInput,
)
from .schemas import Limit, Offset

router = Router(tags=["external-people"])


@router.post(
    "/external-people/{subject_id}/project-conflict", response={200: ExternalPersonDetail, **ERRORS}
)
def resolve_project_conflict(
    request, subject_id: PositiveId, payload: ExternalProjectConflictInput
):
    return services.resolve_external_project_conflict(
        request.auth, subject_id, payload.model_dump()
    )


@router.get("/external-people", response={200: ExternalPeoplePage, **ERRORS})
def external_people(
    request,
    search: str = "",
    project_id: PositiveId | None = None,
    offset: Offset = 0,
    limit: Limit = 20,
    current_only: bool = False,
):
    return services.external_people(
        request.auth,
        search=search,
        project_id=project_id,
        offset=offset,
        limit=limit,
        current_only=current_only,
    )


@router.get("/external-people/{subject_id}", response={200: ExternalPersonDetail, **ERRORS})
def external_person_detail(request, subject_id: PositiveId):
    return services.external_person_detail(request.auth, subject_id)


@router.get("/external-people/{subject_id}/facts", response={200: ExternalPersonFactPage, **ERRORS})
def external_person_facts(request, subject_id: PositiveId, offset: Offset = 0, limit: Limit = 50):
    return services.external_person_facts(request.auth, subject_id, offset=offset, limit=limit)


@router.post("/external-people/{subject_id}/verify", response={200: ExternalPersonDetail, **ERRORS})
def verify_external_person(request, subject_id: PositiveId, payload: ExternalPersonVerify):
    return services.verify_external_person(request.auth, subject_id, payload.model_dump())


@router.post("/external-people/{subject_id}/link", response={200: ExternalPersonDetail, **ERRORS})
def link_external_person(request, subject_id: PositiveId, payload: ExternalPersonLink):
    return services.link_external_person(request.auth, subject_id, payload.model_dump())


@router.post("/external-people/{subject_id}/split", response={200: ExternalPersonDetail, **ERRORS})
def split_external_person(request, subject_id: PositiveId, payload: ExternalPersonSplit):
    return services.split_external_person(request.auth, subject_id, payload.model_dump())


@router.get(
    "/projects/{project_id}/external-people/reconcile-capabilities",
    response={200: ExternalPeopleReconcileCapabilities, **ERRORS},
)
def external_people_reconcile_capabilities(request, project_id: PositiveId):
    return services.external_people_reconcile_capabilities(request.auth, project_id)


@router.post(
    "/projects/{project_id}/external-people/reconcile",
    response={200: ExternalPeopleReconcileOut, **ERRORS},
)
def reconcile_external_people(
    request, project_id: PositiveId, payload: ExternalPeopleReconcileInput
):
    return services.reconcile_external_people(request.auth, project_id, payload.model_dump())
