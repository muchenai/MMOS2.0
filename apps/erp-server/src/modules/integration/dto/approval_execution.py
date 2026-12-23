from datetime import datetime
from typing import Literal

from pydantic import Field, model_validator

from erp_server.business import StrictSchema

ApprovalExecutionType = Literal[
    "PROBATION_CONVERSION", "POSITION_TRANSFER", "RESIGNATION", "PERSONAL_INFO_CHANGE"
]


class ApprovalExecutionInput(StrictSchema):
    version: int = Field(ge=0)
    enabled: bool
    enabled_types: list[ApprovalExecutionType] = Field(min_length=1, max_length=4)
    valid_until: datetime | None = None
    idempotency_key: str = Field(min_length=1, max_length=128, pattern=r"^\S+$")

    @model_validator(mode="after")
    def unique_types(self):
        if len(set(self.enabled_types)) != len(self.enabled_types):
            raise ValueError("审批类型不能重复")
        if self.valid_until is not None and self.valid_until.tzinfo is None:
            raise ValueError("授权有效期须包含时区")
        return self


class ApprovalExecutionConfiguration(StrictSchema):
    config_id: int
    config_version: int
    company_name: str
    version: int
    enabled: bool
    enabled_types: list[ApprovalExecutionType]
    started_at: datetime | None
    personal_info_started_at: datetime | None = None
    valid_until: datetime | None
    runtime_enabled: bool
    can_manage: bool
    last_scan_at: datetime | None
    last_scan_error: str
    department_mapping_count: int
    position_mapping_count: int


class ApprovalExecutionConfigurationPage(StrictSchema):
    items: list[ApprovalExecutionConfiguration]


class ApprovalExecutionCheck(StrictSchema):
    code: str
    label: str
    ok: bool
    blocking: bool
    detail: str


class ApprovalExecutionPreflight(StrictSchema):
    can_enable: bool
    checks: list[ApprovalExecutionCheck]


class ApprovalExecutionRetryInput(StrictSchema):
    idempotency_key: str = Field(min_length=1, max_length=128, pattern=r"^\S+$")


class ApprovalExecutionRetryResult(StrictSchema):
    job_id: int
    state: str


class ApprovalExecutionTarget(StrictSchema):
    id: int
    name: str
    version: int


class ApprovalExecutionTargetPage(StrictSchema):
    items: list[ApprovalExecutionTarget]
    total: int


class ApprovalExecutionJobEntry(StrictSchema):
    job_id: int
    instance_code: str
    serial_number: str | None = None
    person_name: str | None = None
    employee_no: str | None = None
    approval_type: ApprovalExecutionType | Literal["UNKNOWN"]
    state: str
    execution_error: str | None
    source_created_at: datetime | None
    effective_at: datetime | None
    last_checked_at: datetime | None
    can_retry: bool


class ApprovalExecutionJobPage(StrictSchema):
    items: list[ApprovalExecutionJobEntry]
    total: int
