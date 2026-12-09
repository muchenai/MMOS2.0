from datetime import date, datetime
from typing import Literal

from ninja import Schema
from pydantic import Field


class RecruitmentForm(Schema):
    department_id: int
    work_location_ids: list[int]
    position_id: int
    ownership_type: Literal["PROJECT", "DEPARTMENT"]
    ownership_id: int
    capability_direction: str
    project_overview: str = ""
    priority: str
    headcount: int = Field(ge=1, le=9999, strict=True)
    earliest_entry_date: date
    deadline: date
    employment_types: list[str]
    age: str
    currently_employed: str
    majors: list[str]
    institution_levels: list[str]
    keywords: list[str]
    gender: str
    job_hopping: str
    education: list[str]
    experience: list[str]
    written_test: str = ""
    test_answer: str = ""
    test_reviewer_ids: list[int] = Field(default_factory=list)
    byte_account: str = ""
    confidentiality: str = ""
    network_security: str = ""
    workplace_details: str = ""
    face_verification: str = ""
    own_equipment: str = ""
    remarks: str = ""


class RecruitmentSubmit(Schema):
    context_project_id: int | None = Field(default=None, gt=0)
    context_trial_id: int | None = Field(default=None, gt=0)
    idempotency_key: str = Field(min_length=1, max_length=128)
    source: Literal["RECRUITMENT", "TRIAL", "PROJECT"] = "RECRUITMENT"
    form: RecruitmentForm


class RecruitmentResubmit(RecruitmentSubmit):
    version: int


class RecruitmentReview(Schema):
    version: int
    decision: Literal["APPROVED", "REJECTED"]
    reason: str = ""
    idempotency_key: str = Field(min_length=1, max_length=128)


class RecruitmentAssignItem(Schema):
    id: int
    version: int


class RecruitmentAssign(Schema):
    idempotency_key: str = Field(min_length=1, max_length=128)
    hr_person_id: int
    items: list[RecruitmentAssignItem] = Field(min_length=1, max_length=100)


class RecruitmentReassign(Schema):
    version: int
    assignment_version: int
    idempotency_key: str = Field(min_length=1, max_length=128)
    hr_person_id: int
    reason: str = Field(default="", max_length=1000)


class RecruitmentChoice(Schema):
    id: int
    name: str
    department_id: int | None = None


class RecruitmentOwnershipChoice(RecruitmentChoice):
    type: Literal["PROJECT", "DEPARTMENT"]


class RecruitmentCapabilities(Schema):
    can_submit: bool = False
    can_review: bool = False
    can_assign: bool = False
    can_resubmit: bool = False
    can_reassign: bool = False
    can_retry: bool = False


class RecruitmentOptions(Schema):
    applicant_id: int | None
    applicant_name: str
    department_id: int | None
    department_name: str
    conditional_fields: list[str]
    required_conditional_fields: list[str]
    fixed_options: dict[str, list[str]]
    positions: list[RecruitmentChoice]
    work_locations: list[RecruitmentChoice]
    ownerships: list[RecruitmentOwnershipChoice]
    reviewers: list[RecruitmentChoice]
    hr_people: list[RecruitmentChoice]
    capabilities: RecruitmentCapabilities


class RecruitmentEventOut(Schema):
    id: int
    action: str
    actor_id: int | None
    actor_name: str
    version: int
    details: dict
    created_at: datetime


class RecruitmentDeliveryOut(Schema):
    id: int
    operation: str
    status: str
    version: int
    round: int = 1
    assignment_version: int
    error_code: str
    error_message: str
    record_id: str
    external_comment_id: str = ""


class RecruitmentRevisionOut(Schema):
    version: int
    snapshot: dict
    submitted_at: datetime
    submitted_by_id: int


class RecruitmentRequestOut(Schema):
    id: int
    version: int
    status: str
    source: str
    trial_id: int | None = None
    applicant_id: int
    applicant_name: str
    department_name: str
    ownership_name: str
    position_name: str
    headcount: int
    deadline: date
    submitted_at: datetime
    latest_submitted_at: datetime
    form: RecruitmentForm
    snapshot: dict
    rejection_reason: str
    hr_person_id: int | None
    hr_name: str
    assignment_version: int
    ended_at: datetime | None
    end_reason: str
    external_record_id: str
    external_number: str
    capabilities: RecruitmentCapabilities
    events: list[RecruitmentEventOut]
    revisions: list[RecruitmentRevisionOut]
    deliveries: list[RecruitmentDeliveryOut]


class RecruitmentRequestPage(Schema):
    items: list[RecruitmentRequestOut]
    total: int


class RecruitmentAssignmentResult(Schema):
    id: int
    success: bool
    error: str = ""
    request: RecruitmentRequestOut | None = None


class RecruitmentAssignmentBatch(Schema):
    batch_id: int
    results: list[RecruitmentAssignmentResult]
