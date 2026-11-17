from ninja import Router

from erp_server.business import ERRORS

from . import services
from .location_schemas import (
    WorkLocationCreate,
    WorkLocationDelete,
    WorkLocationDeleted,
    WorkLocationOut,
    WorkLocationsOut,
    WorkLocationUpdate,
)

# 路由转换请求数据，由地点服务检查权限并管理事务。
router = Router(tags=["organization"])


@router.get("", response={200: WorkLocationsOut, **ERRORS})
def work_locations(request):
    return services.list_work_locations(request.auth)


@router.post("", response={200: WorkLocationOut, **ERRORS})
def create_work_location(request, payload: WorkLocationCreate):
    return services.save_work_location(request.auth, payload.model_dump())


@router.put("/{location_id}", response={200: WorkLocationOut, **ERRORS})
def update_work_location(request, location_id: int, payload: WorkLocationUpdate):
    return services.save_work_location(request.auth, payload.model_dump(), location_id=location_id)


@router.delete("/{location_id}", response={200: WorkLocationDeleted, **ERRORS})
def delete_work_location(request, location_id: int, payload: WorkLocationDelete):
    # 路由不直接操作表，避免绕过服务中的权限、引用和审计检查。
    return services.delete_work_location(
        request.auth, payload.model_dump(), location_id=location_id
    )
