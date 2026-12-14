from typing import Literal

from ninja import Query, Router, Schema

from erp_server.business import ERRORS, Error

from . import services
from .dto.outing_approval import (
    OfficialOutingDraft,
    OfficialOutingPreview,
    OfficialOutingSubmit,
    OutingDetail,
    OutingDraft,
    OutingPage,
    OutingPreview,
    OutingQuery,
    OutingReceipt,
    OutingSubmit,
    OutingSyncResult,
    OutingTestRequest,
    OutingTestRequests,
)

router = Router()


@router.post(
    "/sync",
    response={200: OutingSyncResult, 503: Error, **ERRORS},
    operation_id="syncOutingApprovals",
)
def sync_outing_approvals(request):
    return services.sync_outing_approvals(request.auth)


class ReadRequestAccepted(Schema):
    accepted: Literal[True]


@router.get("", response={200: OutingPage, **ERRORS}, operation_id="outingApprovals")
def list_outing_approvals(request, query: Query[OutingQuery]):
    return services.outing_page(request.auth, **query.model_dump())


@router.post(
    "/preview", response={200: OutingPreview, **ERRORS}, operation_id="previewOutingApproval"
)
def preview_outing_approval(request, payload: OutingDraft):
    return services.preview_outing(request.auth, payload.model_dump())


@router.post(
    "/local-submissions",
    response={200: OutingReceipt, **ERRORS},
    operation_id="submitLocalOutingApproval",
)
def submit_local_outing_approval(request, payload: OutingSubmit):
    return services.submit_outing(request.auth, payload.model_dump())


@router.get(
    "/test-requests",
    response={200: OutingTestRequests, **ERRORS},
    operation_id="outingTestRequests",
)
def list_outing_test_requests(request):
    return services.outing_test_requests(request.auth)


@router.post(
    "/test-requests/preview",
    response={200: OutingPreview, **ERRORS},
    operation_id="previewOutingTest",
)
def preview_outing_test(request, payload: OutingDraft):
    return services.preview_outing_test(request.auth, payload.model_dump())


@router.post(
    "/test-requests", response={200: OutingTestRequest, **ERRORS}, operation_id="startOutingTest"
)
def start_outing_test(request, payload: OutingSubmit):
    return services.start_outing_test(request.auth, payload.model_dump())


@router.post(
    "/test-requests/{request_id}/refresh",
    response={200: OutingTestRequest, **ERRORS},
    operation_id="refreshOutingTest",
)
def refresh_outing_test(request, request_id: int):
    return services.refresh_outing_test(request.auth, request_id)


@router.get(
    "/requests", response={200: OutingTestRequests, **ERRORS}, operation_id="officialOutingRequests"
)
def list_official_outing_requests(request):
    return services.outing_test_requests(request.auth, official=True)


@router.post(
    "/requests/preview",
    response={200: OfficialOutingPreview, 503: Error, **ERRORS},
    operation_id="previewOfficialOuting",
)
def preview_official_outing(request, payload: OfficialOutingDraft):
    return services.preview_outing_test(request.auth, payload.model_dump(), official=True)


@router.post(
    "/requests", response={200: OutingTestRequest, **ERRORS}, operation_id="submitOfficialOuting"
)
def submit_official_outing(request, payload: OfficialOutingSubmit):
    return services.start_outing_test(request.auth, payload.model_dump(), official=True)


@router.post(
    "/requests/{request_id}/refresh",
    response={200: OutingTestRequest, **ERRORS},
    operation_id="refreshOfficialOuting",
)
def refresh_official_outing(request, request_id: int):
    return services.refresh_outing_test(request.auth, request_id, official=True)


@router.get(
    "/{record_id}", response={200: OutingDetail, **ERRORS}, operation_id="outingApprovalDetail"
)
def outing_approval_detail(request, record_id: int):
    return services.outing_detail(request.auth, record_id)


@router.post(
    "/{record_id}/retry-read",
    response={200: ReadRequestAccepted, **ERRORS},
    operation_id="retryOutingApprovalRead",
)
def retry_outing_approval_read(request, record_id: int):
    return services.retry_outing_read(request.auth, record_id)


@router.post(
    "/{record_id}/rematch",
    response={200: OutingDetail, 503: Error, **ERRORS},
    operation_id="rematchOutingApproval",
)
def rematch_outing_approval(request, record_id: int):
    return services.rematch_outing_approval(request.auth, record_id)
