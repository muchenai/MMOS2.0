from datetime import date
from typing import Annotated

from ninja import Schema
from pydantic import Field

PositiveVersion = Annotated[int, Field(ge=1)]


class ExternalPersonProject(Schema):
    project_id: int
    project_code: str
    project_name: str


class ExternalPersonOut(Schema):
    id: int
    subject_code: str
    display_name: str
    identity_status: str
    version: int
    relation_review_state: str = "NORMAL"
    can_resolve_project_conflict: bool = False
    projects: list[ExternalPersonProject]
    first_work_date: date | None = None
    last_work_date: date | None = None
    can_manage: bool
    can_verify: bool = False
    can_merge: bool = False
    can_split: bool = False


class ExternalPeoplePage(Schema):
    count: int
    items: list[ExternalPersonOut]


class ExternalPersonSource(ExternalPersonProject):
    id: int
    logical_source_id: str
    source_name: str
    version: int


class ExternalPersonFact(Schema):
    id: int
    project_id: int
    project_code: str
    project_name: str
    work_date: date
    work_type: str
    source_record_key: str


class ExternalPersonFactPage(Schema):
    count: int
    items: list[ExternalPersonFact]


class ExternalPersonDetail(ExternalPersonOut):
    sources: list[ExternalPersonSource]
    facts: list[ExternalPersonFact]
    fact_count: int


class ExternalPersonVerify(Schema):
    version: PositiveVersion
    reason: str = Field(min_length=1, max_length=1000)


class ExternalPersonLink(ExternalPersonVerify):
    target_subject_id: int = Field(ge=1)
    target_version: PositiveVersion


class ExternalProjectConflictInput(ExternalPersonVerify):
    project_id: int = Field(ge=1)


class ExternalPersonSplit(ExternalPersonVerify):
    fact_ids: list[Annotated[int, Field(ge=1)]] = Field(min_length=1, max_length=500)
    display_name: str = Field(min_length=1, max_length=128)


class ExternalPeopleReconcileInput(Schema):
    apply: bool = False
    preview_token: str | None = Field(default=None, max_length=4096)


class ExternalPeopleReconcileOut(Schema):
    created: int
    linked: int
    skipped: int
    applied: bool
    preview_token: str | None = None


class ExternalPeopleReconcileCapabilities(Schema):
    can_reconcile: bool
    can_submit_part_time_exception: bool = False
