from datetime import date
from typing import Literal

from ninja import Query, Router

from erp_server.business import ERRORS, PositiveId

from . import services
from .scheduling_schemas import (
    ScheduleCommand,
    ScheduleCounts,
    ScheduleNoticeRetryOut,
    ScheduleOutcome,
    ScheduleRows,
    ScheduleWorkspace,
)
from .schemas import Limit, Offset

router = Router(tags=["personnel-scheduling"])
_LIST_QUERY = Query(None)


@router.get("workspace", response={200: ScheduleWorkspace, **ERRORS})
def schedule_workspace(request):
    return services.scheduling_workspace(request.auth)


@router.get("rows", response={200: ScheduleRows, **ERRORS})
def schedule_rows(
    request,
    view: Literal["roster", "intern", "fulltime", "requests", "rests", "cases", "history"],
    project_id: PositiveId | None = None,
    arrangement_id: PositiveId | None = None,
    case_id: PositiveId | None = None,
    digest_id: PositiveId | None = None,
    row_key: str = "",
    search: str = "",
    project_search: str = "",
    manager_id: PositiveId | None = None,
    classification: str = "",
    relation: str = "",
    status: str = "",
    ability_tags: list[str] | None = _LIST_QUERY,
    educations: list[str] | None = _LIST_QUERY,
    major: str = "",
    starts_from: date | None = None,
    starts_to: date | None = None,
    availability: str = "",
    todo: Literal["confirm", "return"] | None = None,
    offset: Offset = 0,
    limit: Limit = 20,
    select_all: bool = False,
):
    return services.scheduling_rows(
        request.auth,
        view=view,
        project_id=project_id,
        arrangement_id=arrangement_id,
        case_id=case_id,
        digest_id=digest_id,
        row_key=row_key,
        search=search,
        project_search=project_search,
        manager_id=manager_id,
        classification=classification,
        relation=relation,
        status=status,
        ability_tags=ability_tags,
        educations=educations,
        major=major,
        starts_from=starts_from,
        starts_to=starts_to,
        availability=availability,
        todo=todo,
        offset=offset,
        limit=limit,
        select_all=select_all,
    )


@router.get("todo-counts", response={200: ScheduleCounts, **ERRORS})
def schedule_todo_counts(request):
    return services.personnel_schedule_todo_counts(request.auth)


@router.post("actions/{action}", response={200: list[ScheduleOutcome], **ERRORS})
def schedule_action(request, action: str, payload: ScheduleCommand):
    return services.scheduling_command(
        request.auth,
        action,
        payload.request_key,
        [r.model_dump(mode="json", exclude_none=True) for r in payload.rows],
    )


@router.post("notices/{notice_id}/retry", response={200: ScheduleNoticeRetryOut, **ERRORS})
def schedule_notice_retry(request, notice_id: PositiveId):
    return services.retry_personnel_schedule_notice(request.auth, notice_id=notice_id)
