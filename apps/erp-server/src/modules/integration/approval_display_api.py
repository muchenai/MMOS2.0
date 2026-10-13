from ninja import Query, Router

from erp_server.business import ERRORS

from . import services
from .dto.approval_display import ApprovalDisplayDetail, ApprovalDisplayPage, ApprovalDisplayQuery

router = Router(tags=["integration"])


@router.get("", response={200: ApprovalDisplayPage, **ERRORS})
def feishu_approvals(request, query: Query[ApprovalDisplayQuery]):
    return services.approval_display_page(request.auth, **query.model_dump())


@router.get("/{instance_code}", response={200: ApprovalDisplayDetail, **ERRORS})
def feishu_approval_detail(request, instance_code: str):
    return services.approval_display_detail(request.auth, instance_code)
