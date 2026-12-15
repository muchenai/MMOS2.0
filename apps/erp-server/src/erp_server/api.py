import json
import re

from django.core.exceptions import PermissionDenied
from django.http import Http404
from ninja import NinjaAPI, Schema
from ninja.errors import HttpError
from ninja.errors import ValidationError as NinjaValidationError

from modules.annotation.api import router as annotation_router
from modules.approval.api import router as approval_router
from modules.assistant.api import router as assistant_router
from modules.audit.api import router as audit_router
from modules.hr.api import router as hr_router
from modules.iam.api import router as iam_router
from modules.iam.authentication import erp_session
from modules.integration.api import router as integration_router
from modules.integration.cli_file_api import router as cli_file_router
from modules.organization.api import router as organization_router
from modules.payroll.api import router as payroll_router

from .cli import (
    CliError,
    envelope,
    format_validation_errors,
    is_cli_request,
    sanitize_validation_hint,
)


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
    if is_cli_request(request):
        return api.create_response(
            request, envelope(request, error=CliError("FORBIDDEN", 403)), status=403
        )
    return api.create_response(request, {"detail": "无权访问"}, status=403)


@api.exception_handler(NinjaValidationError)
def dto_validation_failed(request, exc):
    if is_cli_request(request):
        return api.create_response(
            request,
            envelope(
                request,
                error=CliError("INVALID_PARAMS", 422, hint=format_validation_errors(exc.errors)),
            ),
            status=422,
        )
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


@api.exception_handler(CliError)
def cli_error(request, exc):
    return api.create_response(request, envelope(request, error=exc), status=exc.status)


@api.exception_handler(Http404)
def object_not_found(request, exc):
    if is_cli_request(request):
        return api.create_response(
            request, envelope(request, error=CliError("NOT_FOUND", 404)), status=404
        )
    return api.create_response(request, {"detail": "Not Found"}, status=404)


@api.exception_handler(HttpError)
def http_error(request, exc):
    if is_cli_request(request):
        codes = {
            401: "AUTHENTICATION_REQUIRED",
            403: "FORBIDDEN",
            404: "NOT_FOUND",
            409: "STATE_CONFLICT",
            422: "INVALID_PARAMS",
        }
        hint = (
            sanitize_validation_hint(getattr(exc, "message", None) or str(exc))
            if exc.status_code == 422
            else "Request rejected"
        )
        return api.create_response(
            request,
            envelope(
                request,
                error=CliError(
                    codes.get(exc.status_code, "REQUEST_FAILED"),
                    exc.status_code,
                    hint=hint,
                ),
            ),
            status=exc.status_code,
        )
    return api.create_response(request, {"detail": str(exc)}, status=exc.status_code)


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
api.add_router("/integrations/cli-files", cli_file_router)
api.add_router("/integrations/", integration_router)
api.add_router("/audit/", audit_router)
api.add_router("/assistant/", assistant_router)
