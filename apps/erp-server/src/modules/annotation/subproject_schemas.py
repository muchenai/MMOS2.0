from typing import Literal
from uuid import UUID

from ninja import Schema
from pydantic import Field, model_validator

from erp_server.business import NonEmpty, PositiveId, StrictSchema

from .pricing import PricingMethod
from .quotation_schemas import Price
from .schemas import ApplicationReview, ApplicationStartDate, Limit, Offset, RoleIds


class SubprojectQuotation(StrictSchema):
    pricing_method: PricingMethod | None = None
    unit_price: Price | None = None
    currency: Literal["CNY"] = "CNY"


class SubprojectParentQuery(StrictSchema):
    search: str = Field(default="", max_length=200)
    offset: Offset = 0
    limit: Limit = 50


class SubprojectProjectFields(StrictSchema):
    company_id: PositiveId | None = None
    customer_id: PositiveId | None = None
    customer_type: Literal["DIRECT", "RESELL"] | None = None
    customer_poc_ids: list[PositiveId] = Field(default_factory=list)
    customer_pm_ids: list[PositiveId] = Field(default_factory=list)
    resource_bp_ids: list[PositiveId] = Field(default_factory=list)
    task_type: str | None = Field(default=None, max_length=100)
    start_date: ApplicationStartDate | None = None
    terminal: str | None = Field(default=None, max_length=200)
    security_level: str | None = Field(default=None, pattern=r"^(L[1-4])?$")
    pa_ids: RoleIds = Field(default_factory=list)
    qa_lead_ids: RoleIds = Field(default_factory=list)
    deputy_pm_id: PositiveId | None = None
    mentor_pm_id: PositiveId | None = None
    project_tag: str | None = Field(default=None, max_length=1000)


class SubprojectDraftFields(StrictSchema):
    initiation_entry: Literal["PM", "PMO"] = "PM"
    pm_id: PositiveId | None = None
    application_id: PositiveId | None = None
    version: int = Field(default=0, ge=0)
    parent_id: PositiveId
    parent_version: PositiveId
    inheritance_token: NonEmpty = Field(max_length=64)
    project_name: str | None = Field(default=None, max_length=200)
    quotation: SubprojectQuotation | None = None
    project_fields: SubprojectProjectFields | None = None
    quotation_customer_id: PositiveId | None = None
    entry_source: Literal["CREATE", "PROJECT_DETAIL"] = "CREATE"
    entry_parent_id: PositiveId | None = None

    @model_validator(mode="after")
    def entry_parent(self):
        if self.entry_source == "PROJECT_DETAIL" and self.entry_parent_id != self.parent_id:
            raise ValueError("项目详情入口必须固定主项目")
        if self.entry_source == "CREATE" and self.entry_parent_id is not None:
            raise ValueError("新建入口不接受固定来源主项目")
        if self.application_id is None and self.version != 0:
            raise ValueError("新草稿版本必须为0")
        return self


class SubprojectDraftInput(SubprojectDraftFields):
    idempotency_key: NonEmpty = Field(max_length=128)


class SubprojectParentOut(Schema):
    id: int
    project_code: str
    project_name: str
    customer_name: str
    pm_name: str
    status: str
    version: int


class SubprojectParentPage(Schema):
    count: int
    items: list[SubprojectParentOut]


class SubprojectInheritanceOut(Schema):
    flow_revision: int = 1
    parent_id: int
    parent_version: int
    inheritance_token: str
    snapshot: dict
    quotation: SubprojectQuotation | None = None
    default_pm_id: int | None = None


class SubprojectAction(StrictSchema):
    version: PositiveId
    idempotency_key: UUID


class SubprojectWithdraw(SubprojectAction):
    reason: NonEmpty = Field(max_length=1000)


class SubprojectReview(ApplicationReview):
    idempotency_key: UUID
