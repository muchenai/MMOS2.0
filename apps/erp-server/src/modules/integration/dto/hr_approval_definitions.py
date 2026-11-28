from datetime import datetime
from typing import Literal

from erp_server.business import StrictSchema

from .approval_display import ApprovalType

HRApprovalCategory = Literal[
    "OUTING_REQUEST",
    "PERSONAL_INFO_CHANGE",
    "BUSINESS_TRIP",
    "SALARY_ADJUSTMENT",
    "POSITION_TRANSFER",
    "PROBATION_CONVERSION",
    "REMOTE_WORK",
    "RESIGNATION",
    "LEAVE_REQUEST",
    "OVERTIME_REQUEST",
]
ApprovalRecordsStatus = Literal["SUPPORTED", "PENDING", "PAUSED", "UNAVAILABLE"]


class HRApprovalDefinition(StrictSchema):
    category: HRApprovalCategory
    name: str
    route: str
    definition_status: Literal["VERIFIED", "PENDING"]
    records_status: ApprovalRecordsStatus
    records_query_type: ApprovalType | None
    can_read_records: bool
    can_create: Literal[False] = False
    can_handle: Literal[False] = False
    reason_code: str
    reason_text: str
    verified_at: datetime | None


class HRApprovalDefinitions(StrictSchema):
    items: list[HRApprovalDefinition]
