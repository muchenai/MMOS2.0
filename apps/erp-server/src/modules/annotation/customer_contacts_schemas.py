from datetime import date, datetime
from typing import Annotated, Literal

from ninja import Schema
from pydantic import ConfigDict, Field

from erp_server.business import PositiveId


class ContactInput(Schema):
    model_config = ConfigDict(extra="forbid")


class CustomerContactCreate(ContactInput):
    company_id: PositiveId
    name: str
    idempotency_key: Annotated[str, Field(min_length=1, max_length=128)]


class CustomerContactUpdate(ContactInput):
    version: Annotated[int, Field(ge=1)]
    company_id: PositiveId
    name: str


class CustomerContactOut(Schema):
    id: int
    customer_id: int
    customer_name: str
    company_id: int | None = None
    company_snapshot: dict | None = None
    name: str
    version: int
    can_edit: bool
    can_view_visits: bool
    project_count: int = 0
    project_roles: list[str] = Field(default_factory=list)
    last_visit_date: date | None = None


class CustomerContactPage(Schema):
    count: int
    items: list[CustomerContactOut]


class CustomerContactCapabilities(Schema):
    can_view_all: bool
    can_manage: bool
    can_view_visits: bool
    can_manage_visits: bool
    can_manage_project_customers_all: bool


class CustomerContactOption(Schema):
    id: int
    name: str


class CustomerContactOptions(Schema):
    count: int
    items: list[CustomerContactOption]


class CustomerContactProject(Schema):
    project_id: int
    project_code: str
    project_name: str
    roles: list[str]


class CustomerContactProjectPage(Schema):
    count: int
    items: list[CustomerContactProject]


class CustomerVisitFields(ContactInput):
    visit_date: date
    content: str
    next_visit_ddl: str = ""
    open_issues: str = ""
    remarks: str = ""


class CustomerVisitCreate(CustomerVisitFields):
    idempotency_key: Annotated[str, Field(min_length=1, max_length=128)]


class CustomerVisitUpdate(CustomerVisitFields):
    version: Annotated[int, Field(ge=1)]


class CustomerVisitOut(CustomerVisitFields):
    id: int
    contact_id: int
    company_id: int | None = None
    company_snapshot: dict = Field(default_factory=dict)
    customer_snapshot: dict = Field(default_factory=dict)
    current_company_snapshot: dict | None = None
    version: int
    actor_name: str
    created_at: datetime
    updated_at: datetime


class CustomerVisitPage(Schema):
    count: int
    items: list[CustomerVisitOut]


class CustomerVisitEntry(CustomerVisitFields):
    id: int
    version: int
    company_snapshot: dict
    contact_name: str | None
    actor_name: str
    updated_at: datetime


class CustomerVisitLedger(Schema):
    count: int
    items: list[CustomerVisitEntry]


class CustomerVisitSummary(Schema):
    last_visit_date: date | None


class CustomerVisitHistory(Schema):
    id: int
    before: dict
    after: dict
    actor_name: str
    created_at: datetime


class CustomerVisitHistoryPage(Schema):
    count: int
    items: list[CustomerVisitHistory]


class ProjectCustomerFields(ContactInput):
    customer_type: Literal["DIRECT", "RESELL"] | None = None
    customer_poc_ids: list[PositiveId] = Field(default_factory=list)
    customer_pm_ids: list[PositiveId] = Field(default_factory=list)
    resource_bp_ids: list[PositiveId] = Field(default_factory=list)


class ProjectCustomerUpdate(ProjectCustomerFields):
    version: Annotated[int, Field(ge=0)]


class ProjectCompanyUpdate(ContactInput):
    company_id: PositiveId | None
    version: Annotated[int, Field(ge=1)]
    reason: Annotated[str, Field(min_length=1, max_length=2000)]


class ProjectCustomerInformation(ProjectCustomerFields):
    company_id: int | None
    company_snapshot: dict | None
    project_version: int
    can_change_company: bool
    project_id: int
    version: int
    customer_poc: list[CustomerContactOption]
    customer_pm: list[CustomerContactOption]
    resource_bp: list[CustomerContactOption]
    can_edit: bool


class ProjectCustomerHistoryPage(Schema):
    count: int
    items: list[CustomerVisitHistory]


class CustomerProjectOut(ProjectCustomerInformation):
    can_view_information: bool
    project_code: str
    project_name: str


class CustomerProjectPage(Schema):
    count: int
    items: list[CustomerProjectOut]
