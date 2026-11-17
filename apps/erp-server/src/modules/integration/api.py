from ninja import Query, Router, Schema, Status

from erp_server.business import ERRORS, Error

from . import services
from .approval_display_api import router as approval_display_router
from .approval_execution_api import router as approval_execution_router
from .approval_mapping_api import router as approval_mapping_router
from .contract_api import router as contract_router
from .dto.directory_accounts import (
    DirectoryAccountConfirmInput,
    DirectoryAccountConfirmOut,
    DirectoryAccountPreviewOut,
    DirectoryAccountSelection,
)
from .dto.directory_review import (
    DepartmentMappingInput,
    DepartmentResolution,
    DirectoryBatchOut,
    DirectoryCancelInput,
    DirectoryConfirmInput,
    DirectoryDecisionOut,
    DirectoryEvidenceInput,
    DirectoryItemDecisionInput,
    DirectoryPreflightOut,
    DirectoryPreviewInput,
    ItemResolution,
    MappingOut,
    MappingPage,
    PersonMappingInput,
    PositionMappingInput,
    SyncItemPage,
    SyncPageQuery,
    SyncQuery,
)
from .dto.sync_configuration import SyncConfigurationOut
from .file_api import router as file_router
from .finance_approval_api import router as finance_approval_router
from .person_link_api import router as person_link_router
from .project_group_api import router as project_group_router
from .project_incentive_api import router as project_incentive_router
from .runtime_status_api import router as runtime_status_router

router = Router(tags=["integration"])
router.add_router("runtime-status", runtime_status_router)
router.add_router("contract-sources", contract_router)
router.add_router("finance-approvals", finance_approval_router)
router.add_router("project-groups", project_group_router)
router.add_router("feishu/approvals", approval_display_router)
router.add_router("feishu/approval-execution", approval_execution_router)
router.add_router("files", file_router)
router.add_router("feishu/configs", approval_mapping_router)
router.add_router("feishu/person-links", person_link_router)


@router.get("feishu/configs", response={200: list[SyncConfigurationOut], **ERRORS})
def directory_configs(request):
    return services.directory_configs(request.auth)


@router.get("feishu/directory/batches", response={200: list[DirectoryBatchOut], **ERRORS})
def directory_batches(request, query: Query[SyncPageQuery]):
    return services.recent_directory_batches(
        request.auth, limit=query.limit, offset=query.offset, q=query.q
    )


@router.get("feishu/directory/batches/{batch_id}/items", response={200: SyncItemPage, **ERRORS})
def directory_items(request, batch_id: int, query: Query[SyncQuery]):
    return services.directory_items(request.auth, batch_id, **query.model_dump())


@router.get("feishu/configs/{config_id}/mappings/{kind}", response={200: MappingPage, **ERRORS})
def directory_mappings(request, config_id: int, kind: str, query: Query[SyncPageQuery]):
    return services.directory_mappings(
        request.auth, config_id, kind, limit=query.limit, offset=query.offset, q=query.q
    )


@router.put(
    "feishu/configs/{config_id}/mappings/persons/{person_id}", response={200: MappingOut, **ERRORS}
)
def save_person_mapping(request, config_id: int, person_id: int, payload: PersonMappingInput):
    """Compatibility no-op for an exact successful owner-bound link receipt.

    preview_version is the confirmed batch's stored version, not a mapping version.
    New or changed identities must use person-link preview and confirmation.
    """
    return services.save_directory_mapping(
        request.auth, config_id, "persons", person_id, payload.model_dump()
    )


@router.put(
    "feishu/configs/{config_id}/mappings/departments/{department_id}",
    response={200: MappingOut, **ERRORS},
)
def save_department_mapping(
    request, config_id: int, department_id: int, payload: DepartmentMappingInput
):
    return services.save_directory_mapping(
        request.auth, config_id, "departments", department_id, payload.model_dump()
    )


@router.put(
    "feishu/configs/{config_id}/mappings/positions/{position_id}",
    response={200: MappingOut, **ERRORS},
)
def save_position_mapping(request, config_id: int, position_id: int, payload: PositionMappingInput):
    return services.save_directory_mapping(
        request.auth, config_id, "positions", position_id, payload.model_dump()
    )


@router.post("feishu/directory/batches", response={200: DirectoryBatchOut, 503: Error, **ERRORS})
def request_directory_batch(request, payload: DirectoryPreviewInput):
    batch = services.request_directory_preview(request.auth, payload.model_dump())
    return services.directory_batch(request.auth, batch.pk)


@router.get("feishu/directory/batches/{batch_id}", response={200: DirectoryBatchOut, **ERRORS})
def directory_batch(request, batch_id: int):
    return services.directory_batch(request.auth, batch_id)


@router.patch(
    "feishu/directory/batches/{batch_id}/items/{item_id}/decision",
    response={200: DirectoryDecisionOut, **ERRORS},
)
def resolve_directory_sync_item(
    request, batch_id: int, item_id: int, payload: DirectoryItemDecisionInput
):
    return services.resolve_directory_sync_item(
        request.auth, batch_id, item_id, payload.model_dump()
    )


@router.patch(
    "feishu/directory/batches/{batch_id}/items/{open_id}",
    response={200: DirectoryBatchOut, 503: Error, **ERRORS},
    deprecated=True,
)
def resolve_directory_item(request, batch_id: int, open_id: str, payload: ItemResolution):
    # 永久关闭的旧协议墓碑；不能把 open_id 当成结构化明细主键或自动升级请求。
    return services.resolve_directory_item(request.auth, batch_id, open_id, **payload.model_dump())


@router.post(
    "feishu/directory/batches/{batch_id}/preflight",
    response={200: DirectoryPreflightOut, **ERRORS},
)
def preflight_directory_import(request, batch_id: int, payload: DirectoryEvidenceInput):
    return services.preflight_directory_import(request.auth, batch_id, payload.model_dump())


@router.patch(
    "feishu/directory/batches/{batch_id}/departments/{external_id}",
    response={200: DirectoryBatchOut, 503: Error, **ERRORS},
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
def confirm_directory_batch(request, batch_id: int, payload: DirectoryConfirmInput):
    batch = services.confirm_directory_import(request.auth, batch_id, payload.model_dump())
    return services.directory_batch(request.auth, batch.pk)


@router.post(
    "feishu/directory/batches/{batch_id}/cancel",
    response={200: DirectoryBatchOut, 503: Error, **ERRORS},
)
def cancel_directory_import(request, batch_id: int, payload: DirectoryCancelInput):
    batch = services.cancel_directory_import(request.auth, batch_id, payload.model_dump())
    return services.directory_batch(request.auth, batch.pk)


@router.post(
    "feishu/directory/batches/{batch_id}/accounts",
    response={200: DirectoryAccountConfirmOut, 503: Error, **ERRORS},
)
def confirm_directory_accounts(request, batch_id: int, payload: DirectoryAccountConfirmInput):
    return services.provision_directory_accounts(request.auth, batch_id, payload.model_dump())


@router.post(
    "feishu/directory/batches/{batch_id}/accounts/preview",
    response={200: DirectoryAccountPreviewOut, **ERRORS},
)
def preview_directory_accounts(request, batch_id: int, payload: DirectoryAccountSelection):
    return services.preview_directory_accounts(request.auth, batch_id, payload.model_dump())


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


router.add_router("project-incentives", project_incentive_router)
