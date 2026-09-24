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


class OrganizationImportResult(Schema):
    counts: dict[str, int]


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
