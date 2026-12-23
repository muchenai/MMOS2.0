from datetime import date, datetime

from ninja import Field, Schema
from pydantic import StrictBool, StrictInt


class CalendarDayInput(Schema):
    company_id: int
    day: date
    is_working_day: bool
    version: int | None = None


class CalendarDayBatchItemInput(Schema):
    day: date
    is_working_day: bool
    version: int | None = None


class CalendarDaysBatchInput(Schema):
    company_id: int
    items: list[CalendarDayBatchItemInput] = Field(min_length=1, max_length=62)


class CalendarDayOut(CalendarDayInput):
    id: int
    is_statutory_paid_holiday: bool = False
    source: str
    category: str
    holiday_name: str
    digest: str = ""
    source_url: str = ""
    fetched_at: datetime | None = None

    @staticmethod
    def resolve_digest(obj):
        return obj.dataset.digest if obj.dataset_id else ""

    @staticmethod
    def resolve_source_url(obj):
        return obj.dataset.source_url if obj.dataset_id else ""

    @staticmethod
    def resolve_fetched_at(obj):
        return obj.dataset.fetched_at if obj.dataset_id else None


class CalendarDaysOut(Schema):
    items: list[CalendarDayOut]
    missing_days: list[date]


class CalendarDaysBatchOut(Schema):
    saved: int
    items: list[CalendarDayOut]


class CalendarAnnualPreviewInput(Schema):
    company_id: int
    year: StrictInt


class CalendarAnnualChange(Schema):
    day: date
    previous: bool | None
    previous_version: int | None
    is_working_day: bool
    category: str
    holiday_name: str
    protected: bool
    financial: bool


class CalendarAnnualPreviewOut(CalendarAnnualPreviewInput):
    token: str
    digest: str
    source_url: str
    papers: list[str]
    fetched_at: datetime
    checked_at: datetime
    expires_at: datetime
    changed_count: int
    manual_count: int
    protected_count: int
    historical_effects: bool
    affected_months: list[str]
    changes: list[CalendarAnnualChange]


class CalendarAnnualApplyInput(Schema):
    company_id: int
    token: str = Field(max_length=2048)
    confirm_history: StrictBool = False


class CalendarAnnualApplyOut(Schema):
    changed_count: int
    pending_count: int
    affected_months: list[str]
    digest: str


class CalendarSyncYearStatus(Schema):
    status: str
    error_code: str = ""
    checked_at: datetime
    attempts: int
    digest: str = ""
    changed_count: int = 0
    pending_count: int = 0
    affected_months: list[str] = Field(default_factory=list)


class CalendarSyncPolicyInput(Schema):
    company_id: int
    enabled: StrictBool
    version: int


class CalendarSyncPolicyOut(CalendarSyncPolicyInput):
    granted_by_id: int | None
    scheduler_enabled: bool
    year_status: dict[str, CalendarSyncYearStatus]


class CalendarStatutoryPaidInput(Schema):
    company_id: int
    month: str = Field(pattern=r"^[1-9][0-9]{3}-(0[1-9]|1[0-2])$")
    paid_dates: list[date] = Field(default_factory=list, max_length=31)
    source_ref: str = Field(min_length=1, max_length=128)


class CalendarStatutoryPaidOut(Schema):
    company_id: int
    month: str
    configured: bool
    source: str
    source_ref: str = ""
    calendar_digest: str = ""
    paid_dates: list[date] = Field(default_factory=list)
    version: int = 0
    editable: bool = True
    locked: bool = False
    lock_reason: str = ""
    stale: bool = False
    recalculated_trial: bool = False
