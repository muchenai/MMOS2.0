from ninja import Query, Router

from erp_server.business import ERRORS, Error

from . import services
from .dto.approval_display import (
    ApprovalDisplayDetail,
    ApprovalDisplayPage,
    ApprovalDisplayQuery,
    ApprovalSyncResult,
)

router = Router(tags=["integration"])


@router.post("/sync", response={200: ApprovalSyncResult, 503: Error, **ERRORS})
def sync_feishu_approvals(request):
    return services.sync_hr_approvals(request.auth)


@router.get("", response={200: ApprovalDisplayPage, **ERRORS})
def feishu_approvals(request, query: Query[ApprovalDisplayQuery]):
    return services.approval_display_page(request.auth, **query.model_dump())


@router.get("/{instance_code}", response={200: ApprovalDisplayDetail, **ERRORS})
def feishu_approval_detail(request, instance_code: str):
    return services.approval_display_detail(request.auth, instance_code)
