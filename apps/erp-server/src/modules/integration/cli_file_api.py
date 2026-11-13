"""Employee-owned cleanup confirmation through Session and CSRF."""

from datetime import datetime

from ninja import Router, Schema
from ninja.errors import HttpError

from erp_server.business import ERRORS, PositiveId
from modules.iam.authentication import ErpSessionAuth

from . import services


class CleanupSessionAuth(ErpSessionAuth):
    def authenticate(self, request, key):
        if request.headers.get("Authorization"):
            raise HttpError(403, "文件清理须通过当前登录会话确认")
        return super().authenticate(request, key)


router = Router(tags=["cli-files"], auth=CleanupSessionAuth())


class CleanupFile(Schema):
    file_id: int
    project_id: int
    original_name: str
    content_type: str
    size: int
    purpose: str
    status: str
    ready_at: datetime | None
    confirmed_at: datetime | None
    error_code: str


class CleanupList(Schema):
    items: list[CleanupFile]


class CleanupResult(Schema):
    file_id: int
    status: str


@router.get("", response={200: CleanupList, **ERRORS})
def candidates(request):
    return {"items": services.my_cli_file_cleanup_candidates(request.auth)}


@router.post("/{file_id}/confirm", response={200: CleanupResult, **ERRORS})
def confirm(request, file_id: PositiveId):
    return services.confirm_cli_file_cleanup(request.auth, file_id)
