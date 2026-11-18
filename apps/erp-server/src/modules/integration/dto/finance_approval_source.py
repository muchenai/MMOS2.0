"""Uninterpreted finance approval source; no ERP payment or cost assertions."""

from dataclasses import dataclass, field


class FinanceApprovalSourceError(ValueError):
    """Only stable diagnostics may cross the external adapter boundary."""

    def __init__(self, code="finance_approval_source_invalid", *, retryable=False):
        self.code = code
        self.retryable = retryable
        super().__init__(code)


@dataclass(frozen=True)
class FinanceApprovalSource:
    app_id: str
    approval_type: str
    approval_code: str
    instance_code: str
    status: str
    reverted: bool
    form_json: str = field(repr=False)
    serial_number: str | None = None
    applicant_open_id: str = ""
    start_time: int | None = None
    end_time: int | None = None


@dataclass(frozen=True)
class FinanceApprovalInstancePage:
    instance_codes: tuple[str, ...]
    has_more: bool
    page_token: str = field(default="", repr=False)
    instance_statuses: tuple[str, ...] = ()
