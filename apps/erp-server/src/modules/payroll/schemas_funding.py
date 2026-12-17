"""汇总与待补显式分开；null 不是零。公开 DTO 不含逐人备资证据。"""

from datetime import datetime
from typing import Literal
from uuid import UUID

from ninja import Schema

from erp_server.business import PositiveId, StrictSchema

from .schemas_monthly_trial import MonthText


class FundingMonthIn(StrictSchema):
    month: MonthText


class FundingGenerateIn(FundingMonthIn):
    idempotency_key: UUID


class FundingIdIn(StrictSchema):
    estimate_id: PositiveId


class FundingNoticeIdIn(StrictSchema):
    notice_id: PositiveId


class FundingStamp(Schema):
    id: int
    month: str
    version: int
    created_at: datetime


class FundingNoticeOut(Schema):
    id: int
    kind: Literal["ESTIMATE", "APPROVAL"]
    state: str
    digest: str
    failure_code: str


class FundingRetryOut(Schema):
    id: int
    audit_id: int


class FundingList(Schema):
    items: list[FundingStamp]
    notices: list[FundingNoticeOut]


class FundingGroup(Schema):
    scope: Literal["COMPANY", "ENTITY"]
    name: str
    entity_id: int | None
    people: int
    ready_people: int
    gross: str | None
    withheld: str | None
    net: str | None
    known_gross: str | None
    known_withheld: str | None
    known_net: str | None
    prior_net: str | None
    change: str | None
    change_percent: str | None
    actual_net: str | None
    variance: str | None
    sources: dict[str, int]
    pending: dict[str, int]
    components: dict[str, str]
    extras: dict[str, str | None]


class FundingDetail(FundingStamp):
    previous_version: int | None
    locked_version: int | None
    groups: list[FundingGroup]


class FundingWorkbook(Schema):
    audit_id: int
    filename: str
    mime_type: str
    sha256: str
    digest: str | None
    content_base64: str | None
