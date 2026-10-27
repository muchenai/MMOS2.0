from datetime import date

from ninja import Router

from erp_server.business import ERRORS

from . import services
from .operating_unsubmitted_schemas import OperatingUnsubmittedOut, OperatingUnsubmittedPage
from .schemas import Limit, Offset

router = Router(tags=["operating-unsubmitted"])


@router.get("/unsubmitted", response={200: OperatingUnsubmittedPage, **ERRORS})
def unsubmitted(
    request,
    project_id: int | None = None,
    pm_id: int | None = None,
    start: date | None = None,
    end: date | None = None,
    search: str = "",
    offset: Offset = 0,
    limit: Limit = 50,
):
    return services.operating_unsubmitted(
        request.auth,
        project_id=project_id,
        pm_id=pm_id,
        start=start,
        end=end,
        search=search,
        offset=offset,
        limit=limit,
    )


@router.get(
    "/projects/{project_id}/weeks/{week_start}", response={200: OperatingUnsubmittedOut, **ERRORS}
)
def preview(request, project_id: int, week_start: date):
    return services.operating_week_preview(request.auth, project_id, week_start)
