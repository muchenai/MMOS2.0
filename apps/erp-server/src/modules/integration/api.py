from ninja import Router, Schema, Status

from erp_server.business import ERRORS, Error

from . import services
from .dto.directory_review import (
    DepartmentResolution,
    DirectoryBatchOut,
    ItemResolution,
)
from .file_api import router as file_router

router = Router(tags=["integration"])
router.add_router("files", file_router)


@router.get("feishu/directory/batches", response={200: list[DirectoryBatchOut], **ERRORS})
def directory_batches(request):
    return services.recent_directory_batches(request.auth)


@router.post("feishu/directory/batches", response={200: DirectoryBatchOut, **ERRORS})
def request_directory_batch(request):
    batch = services.request_directory_sync(request.auth)
    return services.directory_batch(request.auth, batch.pk)


@router.get("feishu/directory/batches/{batch_id}", response={200: DirectoryBatchOut, **ERRORS})
def directory_batch(request, batch_id: int):
    return services.directory_batch(request.auth, batch_id)


@router.patch(
    "feishu/directory/batches/{batch_id}/items/{open_id}",
    response={200: DirectoryBatchOut, **ERRORS},
)
def resolve_directory_item(request, batch_id: int, open_id: str, payload: ItemResolution):
    return services.resolve_directory_item(
        request.auth,
        batch_id,
        open_id,
        action=payload.action,
        department_id=payload.department_id,
        position_id=payload.position_id,
        position_name=payload.position_name,
    )


@router.patch(
    "feishu/directory/batches/{batch_id}/departments/{external_id}",
    response={200: DirectoryBatchOut, **ERRORS},
)
def resolve_directory_department(
    request, batch_id: int, external_id: str, payload: DepartmentResolution
):
    return services.resolve_directory_department(
        request.auth,
        batch_id,
        external_id,
        action=payload.action,
        organization_id=payload.organization_id,
    )


@router.post(
    "feishu/directory/batches/{batch_id}/confirm",
    response={200: DirectoryBatchOut, 503: Error, **ERRORS},
)
def confirm_directory_batch(request, batch_id: int):
    batch = services.confirm_directory_batch(request.auth, batch_id)
    return services.directory_batch(request.auth, batch.pk)


@router.post(
    "feishu/directory/batches/{batch_id}/accounts", response={200: DirectoryBatchOut, **ERRORS}
)
def confirm_directory_accounts(request, batch_id: int):
    batch = services.confirm_directory_accounts(request.auth, batch_id)
    return services.directory_batch(request.auth, batch.pk)


class CallbackUnavailable(Schema):
    code: str
    message: str


@router.post("feishu/approval/events", auth=None, response={503: CallbackUnavailable})
def feishu_approval_event(request):
    # 未完成验签、租户校验及重放防护前，禁止接收事件或回显 challenge。
    # 不提供可绕过安全实现的配置开关；恢复入口须经实现与测试评审。
    return Status(
        503,
        {
            "code": "approval_callback_unavailable",
            "message": "审批事件接收暂未开放",
        },
    )
