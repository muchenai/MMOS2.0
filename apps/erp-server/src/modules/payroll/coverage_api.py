"""受控保障路由；数据访问与权限判断全部委托公开服务。"""

from django.http import HttpResponse
from ninja import File, Query, Router
from ninja.files import UploadedFile

from erp_server.business import ERRORS, Error

from . import schemas_coverage as s
from . import services

router = Router(tags=["payroll"])
WRITE = {200: s.CoverageResult, 503: Error, **ERRORS}


def _actor(request, response):
    response["Cache-Control"] = "private, no-store"
    return request.auth


def _write(request, response, command, key, payload, **extra):
    data = payload.model_dump()
    return services.coverage.execute(
        _actor(request, response), data.pop("kind"), command, idempotency_key=key, **data, **extra
    )


@router.get("/workspace", response={200: s.CoverageWorkspaceOut, **ERRORS})
def coverage_workspace(request, response: HttpResponse, query: Query[s.CoverageQuery]):
    return services.coverage.workspace(_actor(request, response), **query.model_dump())


@router.get("/person-options", response={200: s.CoveragePersonOptionsOut, **ERRORS})
def coverage_person_options(request, response: HttpResponse, kind: s.Kind, keyword: str = ""):
    return services.coverage.person_options(_actor(request, response), kind=kind, keyword=keyword)


@router.get("/precheck", response={200: s.CoveragePrecheckOut, **ERRORS})
def coverage_precheck(request, response: HttpResponse, kind: s.Kind):
    return services.coverage.precheck(_actor(request, response), kind)


@router.post("/generate", response=WRITE)
def coverage_generate(
    request, response: HttpResponse, idempotency_key: s.Key, payload: s.CoverageGenerateIn
):
    return _write(request, response, "generate", idempotency_key, payload)


@router.post("/profile", response=WRITE)
def coverage_profile(
    request, response: HttpResponse, idempotency_key: s.Key, payload: s.CoverageProfileIn
):
    return _write(request, response, "profile", idempotency_key, payload)


@router.post("/request", response=WRITE)
def coverage_request(
    request, response: HttpResponse, idempotency_key: s.Key, payload: s.CoverageRequestIn
):
    return _write(request, response, "request", idempotency_key, payload)


@router.post("/submit", response=WRITE)
def coverage_submit(
    request, response: HttpResponse, idempotency_key: s.Key, payload: s.CoverageSubmitIn
):
    return _write(request, response, "submit", idempotency_key, payload)


@router.post("/evidence", response=WRITE)
def coverage_evidence(
    request,
    response: HttpResponse,
    idempotency_key: s.Key,
    query: Query[s.CoverageSubmitIn],
    file: File[UploadedFile],
):
    return _write(request, response, "evidence", idempotency_key, query, upload=file)


@router.post("/receipt", response=WRITE)
def coverage_receipt(
    request, response: HttpResponse, idempotency_key: s.Key, payload: s.CoverageReceiptIn
):
    return _write(request, response, "receipt", idempotency_key, payload)


@router.post("/bill-stage", response=WRITE)
def coverage_bill_stage(
    request, response: HttpResponse, idempotency_key: s.Key, payload: s.CoverageBillStageIn
):
    return _write(request, response, "bill-stage", idempotency_key, payload)


@router.post("/bill-import", response=WRITE)
def coverage_bill_import(
    request,
    response: HttpResponse,
    idempotency_key: s.Key,
    query: Query[s.CoverageBillImportIn],
    file: File[UploadedFile],
):
    return _write(request, response, "bill-import", idempotency_key, query, upload=file)


@router.post("/bill-confirm", response=WRITE)
def coverage_bill_confirm(
    request, response: HttpResponse, idempotency_key: s.Key, payload: s.CoverageBillConfirmIn
):
    return _write(request, response, "bill-confirm", idempotency_key, payload)


@router.post("/export", response={200: s.CoverageExportOut, **ERRORS})
def coverage_export(
    request, response: HttpResponse, idempotency_key: s.Key, payload: s.CoverageExportIn
):
    return _write(request, response, "export", idempotency_key, payload)


@router.post("/retry", response=WRITE)
def coverage_retry(
    request, response: HttpResponse, idempotency_key: s.Key, payload: s.CoverageRetryIn
):
    return _write(request, response, "retry", idempotency_key, payload)


@router.post("/config", response=WRITE)
def coverage_config(
    request, response: HttpResponse, idempotency_key: s.Key, payload: s.CoverageRuleConfigIn
):
    return _write(request, response, "config", idempotency_key, payload)


@router.post("/incident-note", response=WRITE)
def coverage_incident_note(
    request, response: HttpResponse, idempotency_key: s.Key, payload: s.CoverageIncidentIn
):
    return _write(request, response, "incident-note", idempotency_key, payload)


@router.post("/incident-file", response=WRITE)
def coverage_incident_file(
    request,
    response: HttpResponse,
    idempotency_key: s.Key,
    query: Query[s.CoverageIncidentIn],
    file: File[UploadedFile],
):
    return _write(request, response, "incident-file", idempotency_key, query, upload=file)
