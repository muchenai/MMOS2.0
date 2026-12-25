from ninja import Query, Router

from erp_server.business import ERRORS, Error

from . import services
from .dto.approval_display import (
    ApprovalDisplayDetail,
    ApprovalDisplayPage,
    ApprovalDisplayQuery,
    ApprovalSyncIn,
    ApprovalSyncResult,
    AttendanceApprovalBackfillIn,
    AttendanceApprovalBackfillOut,
)

router = Router(tags=["integration"])


@router.post("/sync", response={200: ApprovalSyncResult, 503: Error, **ERRORS})
def sync_feishu_approvals(request, payload: ApprovalSyncIn | None = None):
    return services.sync_hr_approvals(
        request.auth,
        approval_type=payload.approval_type if payload else None,
    )


@router.post(
    "/attendance-history/backfill",
    response={200: AttendanceApprovalBackfillOut, **ERRORS},
    operation_id="backfillAttendanceApprovalHistory",
)
def backfill_attendance_approval_history(request, payload: AttendanceApprovalBackfillIn):
    return services.backfill_attendance_approval_history(
        request.auth,
        start_date=payload.start_date,
        through_date=payload.through_date,
        approval_types=payload.approval_types,
    )


@router.get("", response={200: ApprovalDisplayPage, **ERRORS})
def feishu_approvals(request, query: Query[ApprovalDisplayQuery]):
    return services.approval_display_page(request.auth, **query.model_dump())


@router.get("/{instance_code}", response={200: ApprovalDisplayDetail, **ERRORS})
def feishu_approval_detail(request, instance_code: str):
    return services.approval_display_detail(request.auth, instance_code)


@router.post(
    "/{instance_code}/rematch", response={200: ApprovalDisplayDetail, 503: Error, **ERRORS}
)
def rematch_feishu_approval(request, instance_code: str):
    return services.rematch_approval_display(request.auth, instance_code)


@router.get(
    "/{instance_code}/attachments/{attachment_index}",
    response={200: bytes, 503: Error, **ERRORS},
)
def feishu_approval_attachment(
    request, instance_code: str, attachment_index: int, preview: bool = False
):
    return services.approval_display_attachment(
        request.auth, instance_code, attachment_index, preview=preview
    )
