from datetime import datetime

from ninja import Router, Schema

from erp_server.business import ERRORS, PositiveId

from . import services

router = Router()


class ProjectMaintenanceEventOut(Schema):
    id: int
    kind: str
    status: str
    error_code: str
    attempts: int
    created_at: datetime
    actor_name: str
    payload: dict
    can_retry: bool


class ProjectMaintenanceHistory(Schema):
    items: list[ProjectMaintenanceEventOut]


@router.get(
    "projects/{project_id}/maintenance", response={200: ProjectMaintenanceHistory, **ERRORS}
)
def history(request, project_id: PositiveId):
    return services.project_maintenance_history(request.auth, project_id)


@router.post(
    "projects/{project_id}/maintenance/{event_id}/retry",
    response={200: ProjectMaintenanceHistory, **ERRORS},
)
def retry(request, project_id: PositiveId, event_id: PositiveId):
    return services.retry_project_maintenance_event(request.auth, project_id, event_id)
