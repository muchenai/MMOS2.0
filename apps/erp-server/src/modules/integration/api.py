from django.core.exceptions import PermissionDenied
from ninja import Router, Schema, Status
from ninja.errors import HttpError

from erp_server.business import ERRORS, Error, StrictSchema

from . import services
from .models import OrganizationSyncBatch

router = Router(tags=["integration"])


class CallbackUnavailable(Schema):
    code: str
    message: str


class OrganizationImportPreviewInput(StrictSchema):
    company_roots: dict[str, int]


class OrganizationImportExecuteInput(StrictSchema):
    batch_id: int
    version: str


class OrganizationImportPreview(Schema):
    batch_id: int
    version: str
    status: str
    counts: dict[str, int]
    conflicts: list[dict]
    items: list[dict]


class OrganizationImportResult(Schema):
    counts: dict[str, int]


class OrganizationCutoverInput(StrictSchema):
    import_batch_id: int


class OrganizationCutoverResult(Schema):
    mode: str
    cutover_at: str


class OrganizationPushConfirmation(StrictSchema):
    batch_id: int
    version: str


class OrganizationPushResult(Schema):
    batch_id: int
    status: str


class OrganizationBatchItem(Schema):
    id: int
    kind: str
    internal_id: int | None
    external_id: str
    status: str
    error_code: str
    attempt_count: int
    before: dict
    after: dict


class OrganizationBatchDetail(Schema):
    batch_id: int
    direction: str
    status: str
    counts: dict
    conflicts: list[dict]
    items: list[OrganizationBatchItem]


class OrganizationReconcileResult(Schema):
    batch_id: int
    checked: int
    conflicts: int


class FeishuTitleLinkInput(StrictSchema):
    job_title_id: str


class FeishuTitleLinkResult(Schema):
    position_id: int
    job_title_id: str


@router.post(
    "feishu/organization/import/preview",
    response={200: OrganizationImportPreview, **ERRORS, 503: Error},
)
def preview_feishu_organization_import(request, payload: OrganizationImportPreviewInput):
    try:
        return services.preview_organization_import(request.auth, payload.company_roots)
    except services.FeishuError:
        raise HttpError(503, "飞书通讯录读取失败") from None
    except ValueError as exc:
        raise HttpError(409, str(exc)) from None


@router.post(
    "feishu/organization/import/execute",
    response={200: OrganizationImportResult, **ERRORS, 503: Error},
)
def execute_feishu_organization_import(request, payload: OrganizationImportExecuteInput):
    try:
        counts = services.execute_organization_import(
            request.auth, payload.batch_id, payload.version
        )
    except OrganizationSyncBatch.DoesNotExist:
        raise HttpError(404, "导入批次不存在") from None
    except services.FeishuError:
        raise HttpError(503, "飞书通讯录读取失败") from None
    except ValueError as exc:
        raise HttpError(409, str(exc)) from None
    return {"counts": counts}


@router.post(
    "feishu/organization/cutover",
    response={200: OrganizationCutoverResult, **ERRORS},
)
def cutover_feishu_organization(request, payload: OrganizationCutoverInput):
    try:
        return services.activate_erp_source(request.auth, payload.import_batch_id)
    except OrganizationSyncBatch.DoesNotExist:
        raise HttpError(404, "导入批次不存在") from None
    except ValueError as exc:
        raise HttpError(409, str(exc)) from None


@router.post(
    "feishu/organization/positions/{position_id}/feishu-title/link",
    response={200: FeishuTitleLinkResult, **ERRORS, 503: Error},
)
def link_feishu_job_title(request, position_id: int, payload: FeishuTitleLinkInput):
    try:
        return services.link_existing_feishu_job_title(
            request.auth, position_id, payload.job_title_id
        )
    except services.FeishuError:
        raise HttpError(503, "飞书职务目录读取失败") from None
    except ValueError as exc:
        raise HttpError(409, str(exc)) from None


@router.post(
    "feishu/organization/push/preview",
    response={200: OrganizationImportPreview, **ERRORS},
)
def preview_feishu_organization_push(request):
    try:
        return services.preview_organization_push(request.auth)
    except ValueError as exc:
        raise HttpError(409, str(exc)) from None


@router.post(
    "feishu/organization/push/confirm",
    response={200: OrganizationPushResult, **ERRORS},
)
def confirm_feishu_organization_push(request, payload: OrganizationPushConfirmation):
    try:
        return services.confirm_organization_push(request.auth, payload.batch_id, payload.version)
    except OrganizationSyncBatch.DoesNotExist:
        raise HttpError(404, "同步批次不存在") from None
    except ValueError as exc:
        raise HttpError(409, str(exc)) from None


@router.get(
    "feishu/organization/batches/{batch_id}",
    response={200: OrganizationBatchDetail, **ERRORS},
)
def get_feishu_organization_batch(request, batch_id: int):
    try:
        return services.organization_batch_detail(request.auth, batch_id)
    except OrganizationSyncBatch.DoesNotExist:
        raise HttpError(404, "同步批次不存在") from None


@router.post(
    "feishu/organization/batches/{batch_id}/retry",
    response={200: OrganizationPushResult, **ERRORS},
)
def retry_feishu_organization_batch(request, batch_id: int):
    try:
        return services.retry_organization_push(request.auth, batch_id)
    except OrganizationSyncBatch.DoesNotExist:
        raise HttpError(404, "同步批次不存在") from None
    except ValueError as exc:
        raise HttpError(409, str(exc)) from None


@router.post(
    "feishu/organization/reconcile",
    response={200: OrganizationReconcileResult, **ERRORS, 503: Error},
)
def reconcile_feishu_organization(request):
    try:
        return services.reconcile_organization(actor=request.auth)
    except services.FeishuError:
        raise HttpError(503, "飞书通讯录读取失败") from None
    except ValueError as exc:
        raise HttpError(409, str(exc)) from None


@router.post(
    "feishu/organization/reconcile/{batch_id}/repush/preview",
    response={200: OrganizationImportPreview, **ERRORS, 503: Error},
)
def preview_feishu_organization_repush(request, batch_id: int):
    try:
        return services.preview_organization_repush(request.auth, batch_id)
    except OrganizationSyncBatch.DoesNotExist:
        raise HttpError(404, "对账批次不存在") from None
    except services.FeishuError:
        raise HttpError(503, "飞书通讯录读取失败") from None
    except ValueError as exc:
        raise HttpError(409, str(exc)) from None


@router.post("feishu/organization/bot/events", auth=None, response={200: dict, **ERRORS})
def organization_bot_event(request):
    try:
        return services.ingest_organization_bot_event(dict(request.headers), request.body)
    except PermissionDenied:
        raise HttpError(403, "事件验证失败") from None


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
