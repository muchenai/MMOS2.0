"""Contract source configuration and task HTTP boundary."""

from datetime import datetime, time
from uuid import UUID

from ninja import Query, Router, Schema
from ninja.errors import HttpError
from pydantic import Field, StrictBool, StrictInt

from erp_server.business import ERRORS, PositiveId, StrictSchema

from . import services

router = Router()


class ContractCompany(Schema):
    id: int
    name: str


class ContractSyncRequest(StrictSchema):
    idempotency_key: str = Field(min_length=1, max_length=128)


class ContractQueued(Schema):
    id: str
    state: str


@router.get("companies", response={200: list[ContractCompany], **ERRORS})
def contract_companies(request):
    return services.contract_configuration_companies(request.auth)


@router.post("{source_id}/sync", response={200: ContractQueued, **ERRORS})
def contract_sync(request, source_id: PositiveId, payload: ContractSyncRequest):
    try:
        job = services.request_contract_sync(request.auth, source_id, payload.idempotency_key)
    except ValueError:
        raise HttpError(409, "合同同步请求无效或已有任务进行中") from None
    return {"id": str(job.pk), "state": job.state}


class ContractCapabilities(Schema):
    view: bool
    configure: bool
    sync: bool
    retry: bool
    history: bool
    delete: bool


class ContractSourceOption(Schema):
    id: int
    company_id: int


@router.get("capabilities", response={200: ContractCapabilities, **ERRORS})
def contract_capabilities(request):
    return services.contract_capabilities(request.auth)


class ContractSourceOptionPage(Schema):
    items: list[ContractSourceOption]
    count: int
    offset: int
    limit: int


@router.get("sync-options", response={200: ContractSourceOptionPage, **ERRORS})
def contract_sync_options(request, offset: int = 0, limit: int = 50):
    if set(request.GET) - {"offset", "limit"} or offset < 0 or not 1 <= limit <= 100:
        raise HttpError(422, "分页范围无效")
    return services.contract_source_page(request.auth, "sync", offset=offset, limit=limit)


class ContractPageQuery(Schema):
    offset: int = Field(0, ge=0)
    limit: int = Field(50, ge=1, le=100)


def _page_query(request):
    if set(request.GET) - {"offset", "limit"}:
        raise HttpError(422, "不支持的查询参数")


class ContractSourceConfiguration(Schema):
    id: int
    company_id: int
    tenant_key: str
    app_id: str
    app_profile: str
    base_id: str
    table_id: str
    view_id: str
    field_mapping: dict[str, str]
    field_status: dict[str, dict[str, str | None]]
    schema_digest: str
    mapping_version: int
    sync_enabled: bool
    weekday: int | None
    scheduled_time: time | None
    timezone: str
    last_success_at: datetime | None


class ContractSourceConfigurationPage(Schema):
    items: list[ContractSourceConfiguration]
    count: int
    offset: int
    limit: int


class ContractSourceInput(StrictSchema):
    company_id: PositiveId
    tenant_key: str = Field(min_length=1, max_length=128)
    app_id: str = Field(min_length=1, max_length=128)
    base_id: str = Field(min_length=1, max_length=128)
    table_id: str = Field(min_length=1, max_length=128)
    view_id: str = Field(min_length=1, max_length=128)
    field_mapping: dict[str, str]


class ContractConfigInput(StrictSchema):
    expected_version: StrictInt = Field(ge=1)
    field_mapping: dict[str, str]
    sync_enabled: StrictBool
    weekday: StrictInt | None = Field(ge=0, le=6)
    scheduled_time: time | None


class ContractSourceDeleteInput(StrictSchema):
    expected_version: StrictInt = Field(ge=1)
    reason: str = Field(default="", max_length=1000)


@router.post("{source_id}/delete", response={200: ContractQueued, **ERRORS})
def contract_delete(request, source_id: PositiveId, payload: ContractSourceDeleteInput):
    try:
        source = services.delete_contract_source(request.auth, source_id, **payload.model_dump())
    except ValueError as exc:
        message = "配置已变更，请刷新后重试"
        if str(exc) == "contract_source_busy":
            message = "仍有同步或附件归档任务进行中，请等待任务结束后再删除"
        raise HttpError(409, message) from None
    return {"id": str(source.pk), "state": "DELETED"}


class ContractPreflight(Schema):
    schema_digest: str
    field_status: dict[str, dict[str, str | None]]


class ContractDiagnostic(Schema):
    source_record_id: str
    code: str
    field: str | None


class ContractHistoryDiagnostic(ContractDiagnostic):
    attempt_serial: int


class ContractJob(Schema):
    id: str
    source_id: int
    state: str
    attempt_count: int
    retry_cycle: int
    created_count: int
    updated_count: int
    unchanged_count: int
    failed_count: int
    error_code: str
    started_at: datetime | None
    completed_at: datetime | None
    last_success_at: datetime | None
    diagnostics: list[ContractDiagnostic]
    diagnostics_total: int
    diagnostics_truncated: bool
    history_diagnostics: list[ContractHistoryDiagnostic]
    history_diagnostics_total: int
    history_diagnostics_truncated: bool
    can_retry: bool


class ContractJobPage(Schema):
    items: list[ContractJob]
    count: int
    offset: int
    limit: int


class ContractHistorySource(Schema):
    id: int
    company_id: int
    sync_enabled: bool
    last_success_at: datetime | None
    last_success_job_id: str | None


@router.get("", response={200: ContractSourceConfigurationPage, **ERRORS})
def contract_sources(request, query: Query[ContractPageQuery]):
    _page_query(request)
    return services.contract_source_page(request.auth, "configure", **query.model_dump())


@router.get("preset", response={200: dict[str, str], **ERRORS})
def contract_preset(request):
    services.authorize_contract(request.auth, "integration.configure_contract_sources")
    return dict(services.KNOWN_SOURCE_MAPPING)


@router.post("preflight", response={200: ContractPreflight, **ERRORS})
def contract_preflight(request, payload: ContractSourceInput):
    try:
        return services.preflight_contract_source(request.auth, **payload.model_dump())
    except ValueError:
        raise HttpError(422, "来源配置或元数据校验失败") from None


@router.post("", response={200: ContractQueued, **ERRORS})
def contract_provision(request, payload: ContractSourceInput):
    try:
        source = services.provision_contract_source(request.auth, **payload.model_dump())
    except ValueError as exc:
        if str(exc) == "contract_source_exists":
            raise HttpError(409, "已有合同同步配置，请先删除原配置后再配置") from None
        raise HttpError(422, "来源配置或元数据校验失败") from None
    return {"id": str(source.pk), "state": "DISABLED"}


class ContractHistorySourcePage(Schema):
    items: list[ContractHistorySource]
    count: int
    offset: int
    limit: int


@router.get("history", response={200: ContractHistorySourcePage, **ERRORS})
def contract_history_sources(request, query: Query[ContractPageQuery]):
    _page_query(request)
    return services.contract_source_page(request.auth, "history", **query.model_dump())


@router.get("{source_id}/history", response={200: ContractJobPage, **ERRORS})
def contract_history(request, source_id: PositiveId, query: Query[ContractPageQuery]):
    _page_query(request)
    return services.contract_sync_jobs_page(request.auth, source_id, **query.model_dump())


@router.get("jobs/{job_id}", response={200: ContractJob, **ERRORS})
def contract_job(request, job_id: UUID):
    return services.get_contract_sync_status(request.auth, job_id)


@router.post("jobs/{job_id}/retry", response={200: ContractQueued, **ERRORS})
def contract_retry(request, job_id: UUID, payload: ContractSyncRequest):
    try:
        job = services.retry_contract_sync(request.auth, job_id, payload.idempotency_key)
    except ValueError:
        raise HttpError(409, "任务不能重试，请刷新状态") from None
    return {"id": str(job.pk), "state": job.state}


class ContractRetryOption(Schema):
    id: str
    source_id: int
    state: str


class ContractRetryOptionPage(Schema):
    items: list[ContractRetryOption]
    count: int
    offset: int
    limit: int


@router.get("retry-options", response={200: ContractRetryOptionPage, **ERRORS})
def contract_retry_options(request, query: Query[ContractPageQuery]):
    _page_query(request)
    return services.contract_retry_options_page(request.auth, **query.model_dump())


@router.put("{source_id}", response={200: ContractQueued, **ERRORS})
def contract_configure(request, source_id: PositiveId, payload: ContractConfigInput):
    try:
        source = services.configure_contract_source(request.auth, source_id, **payload.model_dump())
    except ValueError:
        raise HttpError(409, "配置已变更或校验失败，请重新读取后检查") from None
    return {"id": str(source.pk), "state": "ENABLED" if source.sync_enabled else "DISABLED"}
