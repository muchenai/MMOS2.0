"""Permission-scoped read-only contract projections."""

from datetime import date, datetime
from typing import Literal

from ninja import Query, Router, Schema
from ninja.errors import HttpError
from pydantic import Field, create_model

from erp_server.business import ERRORS, PositiveId
from modules.iam.finance_schemas import FinanceFieldAccessMap
from modules.integration.services import CONTRACT_FIELDS

from . import services

router = Router()


class ContractPerson(Schema):
    id: str
    name: str | None = None


class ContractLink(Schema):
    url: str
    text: str | None = None


class ContractAttachment(Schema):
    name: str | None = None
    mime: str | None = None
    size: int | None = None


class ContractArchivedAttachment(Schema):
    field_key: str
    field_access: FinanceFieldAccessMap
    id: int
    field: str
    name: str | None
    size: int | None
    content_type: str | None
    status: Literal["PENDING", "RUNNING", "READY", "FAILED"] | None
    error_code: str | None
    error_message: str | None
    current: bool
    download_url: str | None
    preview_url: str | None
    can_retry: bool


class ContractFieldStatus(Schema):
    status: Literal["mapped", "source_unavailable"]
    source_field_id: str | None


Link = str | ContractLink
Formula = str | bool | list[str | bool | None] | None
field_types = {name: str | None for name in CONTRACT_FIELDS}
field_types.update(
    {
        "申请编号": Link | None,
        "合同附件（超链接）": Link | None,
        "双签合同附件": list[Link] | None,
        "合同扫描件": list[ContractAttachment] | None,
        "合同扫描件附件": list[ContractAttachment] | None,
        "负责人": list[ContractPerson] | None,
        "创建人": list[ContractPerson] | None,
        "人工已复核": bool | None,
        **{
            name: Formula
            for name in ("合同月数", "月均费用", "预算科目", "本月费用", "是否物资采购")
        },
    }
)
ContractValues = create_model(
    "ContractValues", __base__=Schema, **{name: (kind, ...) for name, kind in field_types.items()}
)
ContractStatuses = create_model(
    "ContractStatuses",
    __base__=Schema,
    **{name: (ContractFieldStatus | None, ...) for name in CONTRACT_FIELDS},
)


class ContractRow(Schema):
    field_access: FinanceFieldAccessMap
    id: int
    company_id: int
    number: str | None
    name: str | None
    contract_type: str | None
    status: str | None
    party_a: str | None
    party_b: str | None
    owner: list[ContractPerson] | None
    amount: str | None
    signing_date: date | None
    start_date: date | None
    end_date: date | None
    source_updated_at: datetime | None
    last_success_at: datetime | None
    missing_from_scan: bool


class ContractDetail(ContractRow):
    values: ContractValues
    field_status: ContractStatuses
    source_entry_url: str | None
    attachments: list[ContractArchivedAttachment]


class ContractPage(Schema):
    field_access: FinanceFieldAccessMap
    items: list[ContractRow]
    count: int
    offset: int
    limit: int


class ContractQuery(Schema):
    search: str = Field("", max_length=1024)
    type: str = Field("", max_length=1024)
    status: str = Field("", max_length=1024)
    offset: int = Field(0, ge=0)
    limit: int = Field(50, ge=1, le=100)


@router.get("contracts", response={200: ContractPage, **ERRORS})
def contracts(request, query: Query[ContractQuery]):
    if set(request.GET) - {"search", "type", "status", "offset", "limit"}:
        raise HttpError(422, "不支持的查询参数")
    return services.list_contracts(request.auth, **query.model_dump())


class ContractFilterChoice(Schema):
    value: str
    label: str


class ContractFilterOptions(Schema):
    count: int
    items: list[ContractFilterChoice]


class ContractFilterQuery(Schema):
    search: str = Field("", max_length=1024)
    offset: int = Field(0, ge=0)
    limit: int = Field(50, ge=1, le=100)


@router.get("contracts/filter-options/{kind}", response={200: ContractFilterOptions, **ERRORS})
def contract_filter_options(
    request, kind: Literal["contract_type", "status"], query: Query[ContractFilterQuery]
):
    if set(request.GET) - {"search", "offset", "limit"}:
        raise HttpError(422, "不支持的查询参数")
    return services.contract_filter_options(request.auth, kind, **query.model_dump())


class ContractSummary(Schema):
    active_count: int | None
    expiring_count: int | None
    expiring_days: int
    as_of: date


@router.get("contracts/summary", response={200: ContractSummary, **ERRORS})
def contract_summary(request):
    if request.GET:
        raise HttpError(422, "不支持的查询参数")
    return services.contract_summary(request.auth)


@router.get("contracts/{contract_id}", response={200: ContractDetail, **ERRORS})
def contract_detail(request, contract_id: PositiveId):
    return services.get_contract(request.auth, contract_id)


@router.get("contracts/{contract_id}/attachments/{attachment_id}", response=ERRORS)
def contract_attachment_file(
    request, contract_id: PositiveId, attachment_id: PositiveId, preview: bool = False
):
    from modules.integration.services import download_contract_attachment

    return download_contract_attachment(request.auth, contract_id, attachment_id, preview=preview)


@router.post(
    "contracts/{contract_id}/attachments/{attachment_id}/retry",
    response={200: ContractArchivedAttachment, **ERRORS},
)
def contract_attachment_retry(request, contract_id: PositiveId, attachment_id: PositiveId):
    from modules.integration.services import retry_contract_attachment

    return retry_contract_attachment(request.auth, contract_id, attachment_id)
