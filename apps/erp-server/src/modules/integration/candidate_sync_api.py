"""HTTP entry points for candidate sync jobs."""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from ninja import Query, Router, Schema, Status
from pydantic import Field

from erp_server.business import ERRORS, Error, StrictSchema

from . import services

router = Router(tags=["candidate-sync"])
CandidateJobState = Literal["PENDING", "RUNNING", "PARTIAL", "FAILED", "SUCCEEDED"]
CandidateJobKind = Literal["regular", "refresh", "supplement", "arrival"]


class CandidateJobRequestKey(StrictSchema):
    request_key: str = Field(min_length=1, max_length=128)


class CandidateJobInput(CandidateJobRequestKey):
    kind: CandidateJobKind
    name: str | None = Field(default=None, max_length=128)
    arrival_from: date | None = None
    arrival_through: date | None = None


class CandidateSyncPreviewInput(StrictSchema):
    name: str | None = Field(default=None, max_length=128)
    arrival_from: date | None = None
    arrival_through: date | None = None


class CandidateSyncPreviewItem(Schema):
    record_id: str
    name: str | None = None
    recruitment_number: str | None = None
    role: str | None = None
    project: str | None = None
    personnel_type: str | None = None
    arrival_date: str | None = None
    first_day_status: str | None = None
    sync_status: Literal["existing", "new_internal", "new_external", "review"]


class CandidateSyncPreviewPage(Schema):
    items: list[CandidateSyncPreviewItem]
    total: int
    has_more: bool


class CandidateJobReceipt(Schema):
    id: UUID
    state: CandidateJobState


class CandidateJobConditions(Schema):
    name: str | None = None
    arrival_from: date | None = None
    arrival_through: date | None = None


class CandidateJobSummary(CandidateJobReceipt):
    kind: CandidateJobKind
    business_date: date
    conditions: CandidateJobConditions = Field(default_factory=CandidateJobConditions)
    requester_name: str | None = None
    candidate_names: list[str] = Field(default_factory=list)
    total_items: int = 0
    read_complete: bool
    cursor: str
    page_count: int
    expected_total: int | None
    attempt_count: int
    next_attempt_at: datetime | None
    mapping_version: int
    error_code: str
    created_at: datetime
    completed_at: datetime | None


class CandidateJobItem(Schema):
    record_id: str
    name: str | None = None
    recruitment_number: str | None = None
    arrival_date: str | None = None
    outcome: str
    issue: str
    state: Literal["PENDING", "APPLIED", "COMPLETE", "FAILED"]


class CandidateJobDetail(CandidateJobSummary):
    results: list[CandidateJobItem]
    total: int
    counts: dict[str, int]
    can_retry: bool


class CandidateJobPage(Schema):
    items: list[CandidateJobSummary]
    total: int
    last_complete_read_at: datetime | None
    sync_enabled: bool


class CandidateJobsQuery(Schema):
    page: int = Field(default=1, ge=1, le=100_000)
    page_size: int = Field(default=20, ge=1, le=100)


@router.get("", response={200: CandidateJobPage, **ERRORS}, operation_id="candidateSyncJobs")
def candidate_sync_jobs(request, query: Query[CandidateJobsQuery]):
    return services.candidate_sync_jobs(request.auth, **query.model_dump())


@router.post(
    "",
    response={202: CandidateJobReceipt, 503: Error, **ERRORS},
    operation_id="requestCandidateSync",
)
def request_candidate_sync(request, payload: CandidateJobInput):
    return Status(202, services.request_candidate_sync(request.auth, **payload.model_dump()))


@router.post(
    "/preview",
    response={200: CandidateSyncPreviewPage, 502: Error, 503: Error, **ERRORS},
    operation_id="previewCandidateSync",
)
def preview_candidate_sync(request, payload: CandidateSyncPreviewInput):
    return services.preview_candidate_sync(request.auth, **payload.model_dump())


@router.get(
    "{job_id}", response={200: CandidateJobDetail, **ERRORS}, operation_id="candidateSyncJob"
)
def candidate_sync_job(request, job_id: UUID, query: Query[CandidateJobsQuery]):
    return services.candidate_sync_job(request.auth, job_id, **query.model_dump())


@router.post(
    "{job_id}/retry",
    response={202: CandidateJobReceipt, 503: Error, **ERRORS},
    operation_id="retryCandidateSync",
)
def retry_candidate_sync(request, job_id: UUID, payload: CandidateJobRequestKey):
    result = services.retry_candidate_sync(request.auth, job_id, payload.request_key)
    return Status(202, result)
