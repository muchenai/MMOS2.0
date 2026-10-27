import json
import re

from django.core.exceptions import PermissionDenied
from ninja import NinjaAPI, Schema
from ninja.errors import ValidationError as NinjaValidationError

from modules.annotation.api import router as annotation_router
from modules.approval.api import router as approval_router
from modules.assistant.api import router as assistant_router
from modules.audit.api import router as audit_router
from modules.hr.api import router as hr_router
from modules.iam.api import router as iam_router
from modules.iam.authentication import erp_session
from modules.integration.api import router as integration_router
from modules.organization.api import router as organization_router
from modules.payroll.api import router as payroll_router


class ApiRootSchema(Schema):
    service: str
    version: str
    openapi: str
    docs: str


class HealthSchema(Schema):
    status: str
    service: str


api = NinjaAPI(
    title="MMOS API",
    version="1.0.0",
    auth=erp_session,
)


@api.exception_handler(PermissionDenied)
def permission_denied(request, exc):
    return api.create_response(request, {"detail": "无权访问"}, status=403)


@api.exception_handler(NinjaValidationError)
def dto_validation_failed(request, exc):
    match = re.fullmatch(
        r"/api/v1/annotation-projects/operations/reports(?:/(\d+)(/comment)?)?", request.path
    )
    if match and request.method in {"POST", "PATCH"} and getattr(request, "auth", None):
        from modules.annotation.services import record_operating_report_failure

        try:
            body = json.loads(request.body)
        except (ValueError, UnicodeDecodeError):
            body = {}
        report_id = int(match[1]) if match[1] and len(match[1]) <= 19 else None
        record_operating_report_failure(
            request.auth,
            operation="COMMENT" if match[2] else "UPDATE" if report_id else "CREATE",
            reason_code="VALIDATION_FAILED",
            report_id=report_id,
            project_id=body.get("project_id") if not report_id and isinstance(body, dict) else None,
        )
    return api.create_response(request, {"detail": exc.errors}, status=422)


@api.get("/", auth=None, tags=["system"], response=ApiRootSchema)
def api_root(request):
    return {
        "service": "erp-server",
        "version": api.version,
        "openapi": "/api/v1/openapi.json",
        "docs": "/api/v1/docs",
    }


@api.get("/health", auth=None, tags=["system"], response=HealthSchema)
def health(request):
    return {"status": "ok", "service": "erp-server"}


api.add_router("/iam/", iam_router)
api.add_router("/organization/", organization_router)
api.add_router("/hr/", hr_router)
api.add_router("/annotation-projects/", annotation_router)
api.add_router("/payroll/", payroll_router)
api.add_router("/approvals/", approval_router)
api.add_router("/integrations/", integration_router)
api.add_router("/audit/", audit_router)
api.add_router("/assistant/", assistant_router)
