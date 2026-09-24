from ninja import Router
from ninja.errors import HttpError

from erp_server.business import ERRORS

from . import services
from .models import Organization, Position
from .schemas import (
    AssignmentSummaryPage,
    DepartmentCreate,
    DepartmentOut,
    DepartmentPatch,
    PositionCreate,
    PositionOut,
    PositionPatch,
)

router = Router(tags=["organization"])


def _department_out(item: Organization) -> dict:
    return {
        "id": item.pk,
        "organization_code": item.organization_code,
        "organization_name": item.organization_name,
        "organization_type": item.organization_type,
        "parent_id": item.parent_id,
        "status": item.status,
    }


def _position_out(item: Position) -> dict:
    return {
        "id": item.pk,
        "position_code": item.position_code,
        "position_name": item.position_name,
        "company_id": item.organization_id,
        "status": item.status,
    }


def _save(service, *args, **kwargs):
    try:
        return service(*args, **kwargs)
    except (Organization.DoesNotExist, Position.DoesNotExist):
        raise HttpError(404, "记录不存在") from None
    except ValueError as exc:
        raise HttpError(409, str(exc)) from None


@router.get("departments", response={200: list[DepartmentOut], **ERRORS})
def departments(request):
    return services.list_departments(request.auth)


@router.post("departments", response={200: DepartmentOut, **ERRORS})
def create_department(request, payload: DepartmentCreate):
    return _department_out(_save(services.save_department, request.auth, payload.model_dump()))


@router.patch("departments/{department_id}", response={200: DepartmentOut, **ERRORS})
def update_department(request, department_id: int, payload: DepartmentPatch):
    return _department_out(
        _save(
            services.save_department,
            request.auth,
            payload.model_dump(exclude_unset=True),
            department_id,
        )
    )


@router.get("positions", response={200: list[PositionOut], **ERRORS})
def positions(request):
    return services.list_positions(request.auth)


@router.get("assignments", response={200: AssignmentSummaryPage, **ERRORS})
def assignments(request, department_id: int | None = None, limit: int = 50, offset: int = 0):
    try:
        return services.list_assignment_summaries(
            request.auth, department_id=department_id, limit=limit, offset=offset
        )
    except ValueError as exc:
        raise HttpError(400, str(exc)) from None


@router.post("positions", response={200: PositionOut, **ERRORS})
def create_position(request, payload: PositionCreate):
    return _position_out(_save(services.save_position, request.auth, payload.model_dump()))


@router.patch("positions/{position_id}", response={200: PositionOut, **ERRORS})
def update_position(request, position_id: int, payload: PositionPatch):
    return _position_out(
        _save(
            services.save_position,
            request.auth,
            payload.model_dump(exclude_unset=True),
            position_id,
        )
    )
