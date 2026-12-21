"""Unified draft fields. Missing mandatory fields are checked at submission."""

from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import Field, StrictBool, model_validator

from erp_server.business import PositiveId

from .pricing import PricingMethod
from .schemas import RequirementInput, RoleIds
from .subproject_schemas import SubprojectProjectFields, SubprojectQuotation


class InlineRequirement(RequirementInput):
    name: str = Field(default="", max_length=200)
    customer_id: PositiveId | None = None
    business_type: str = Field(default="", max_length=100)
    attachment_file_ids: list[PositiveId] = Field(default_factory=list, max_length=10)


class InitiationBusinessFields(SubprojectProjectFields):
    project_name: str = Field(default="", max_length=200)
    project_type: Literal["ORDINARY", "SUBPROJECT"] = "ORDINARY"
    parent_id: PositiveId | None = None
    pm_id: PositiveId | None = None
    pricing_method: PricingMethod | Literal[""] = ""
    plan_end_date: date | None = None
    execution_plan: str = Field(default="", max_length=20000)
    purpose: str = Field(default="", max_length=1000)
    rule_document_url: str = Field(default="", max_length=2000)
    application_note: str = Field(default="", max_length=4000)
    trial_reason: str = Field(default="", max_length=2000)
    quotation_reason: str = Field(default="", max_length=2000)
    source_requirement_id: PositiveId | None = None
    source_requirement_version: PositiveId | None = None
    quotation: SubprojectQuotation | None = None


class ReviewBusinessFields(InitiationBusinessFields):
    append_attachment_file_ids: list[PositiveId] = Field(
        default_factory=list, min_length=1, max_length=10
    )


class UnifiedApplicationInput(InitiationBusinessFields):
    application_id: PositiveId | None = None
    version: int = Field(ge=0, default=0)
    action: Literal["SAVE", "SUBMIT", "DIRECT"]
    initiation_entry: Literal["PM", "PMO"] = "PM"
    idempotency_key: UUID
    entry_source: Literal["CREATE", "PROJECT_DETAIL"] = "CREATE"
    entry_parent_id: PositiveId | None = None
    parent_version: PositiveId | None = None
    requirement_input: InlineRequirement | None = None
    requirement_supplement: str = Field(default="", max_length=20000)
    append_attachment_file_ids: RoleIds = Field(default_factory=list, max_length=10)
    requires_trial: StrictBool | None = None
    quotation_timing: Literal["BEFORE_START", "DEFERRED_BEFORE_ACCEPTANCE"] | None = None
    auto_create_feishu_group: StrictBool | None = None

    @model_validator(mode="after")
    def validate_identity(self):
        if (self.application_id is None) != (self.version == 0):
            raise ValueError("保存已有申请须指定当前版本")
        if self.entry_source == "PROJECT_DETAIL":
            if not self.entry_parent_id or self.entry_parent_id != self.parent_id:
                raise ValueError("项目详情入口必须固定主项目")
        elif self.entry_parent_id is not None:
            raise ValueError("独立入口不得指定固定主项目")
        if self.initiation_entry == "PM" and self.auto_create_feishu_group is False:
            raise ValueError("PM 送审通过后须自动建群")
        return self
