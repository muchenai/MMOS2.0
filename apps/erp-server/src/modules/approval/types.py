from dataclasses import dataclass, field
from datetime import date, datetime


@dataclass(frozen=True)
class NormalizedApproval:
    instance_code: str
    approval_type: str
    status: str
    employee_no: str
    tenant_key: str = ""
    definition_code: str = ""
    effective_date: date | None = None
    organization_code: str | None = None
    position_code: str | None = None
    occurred_at: datetime | None = None
    payload: dict = field(default_factory=dict)
