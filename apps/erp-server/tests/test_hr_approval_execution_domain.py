"""HR applies only evidenced lifecycle changes and preserves historical facts."""

import hashlib
import json
from dataclasses import replace
from datetime import timedelta
from uuid import uuid4

import pytest
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from ninja.errors import HttpError

from granular_helpers import grant_operation
from modules.hr import services as hr
from modules.hr.models import PersonLifecycleHistory, PersonnelChange, ProbationConversion
from modules.integration import services as integration
from modules.integration.feishu.approval_field_mapping import MAPPINGS
from modules.integration.models import (
    ApprovalEvidence,
    ApprovalExecutionCommand,
    ApprovalExecutionJob,
    ApprovalExecutionPolicy,
)
from test_approval_inbox import approval_config, ingest  # noqa: F401
from test_approval_inbox import request as signed_request
from test_approval_lifecycle_pipeline import pipeline as lifecycle_pipeline  # noqa: F401
from test_approval_lifecycle_pipeline import process
from test_hr_display import roster as display_roster  # noqa: F401
from test_sync_queries import sync_roster  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def pipeline(request):
    # Transactional WebSocket tests flush data-migration permissions between modules.
    from django.contrib.auth.models import Permission
    from django.contrib.contenttypes.models import ContentType

    from modules.integration.models import IntegrationSyncBatch

    Permission.objects.get_or_create(
        content_type=ContentType.objects.get_for_model(IntegrationSyncBatch),
        codename="view_approval_events",
        defaults={"name": "查看飞书审批事件"},
    )
    return request.getfixturevalue("lifecycle_pipeline")


@pytest.fixture
def roster(request):
    return request.getfixturevalue("display_roster")


def convert(pipeline):
    mapping = MAPPINGS["PROBATION_CONVERSION"]
    pipeline["authority"].operation = "PROBATION_CONVERSION"
    pipeline["authority"].save()
    pipeline["remote"]["detail"] = replace(
        pipeline["remote"]["detail"],
        approval_code=mapping.approval_code,
        controls=(
            {
                "id": mapping.subject_widget_id,
                "type": "contact",
                "open_ids": ["ou_employee"],
                "value": ["employee-user"],
            },
            {
                "id": mapping.fields["conversion_date"],
                "type": "date",
                "value": f"{timezone.localdate()}T00:00:00+08:00",
            },
        ),
    )
    return process(ingest(*signed_request(approval_code=mapping.approval_code)))


def test_unconfirmed_trial_status_is_unknown_in_directory_and_detail(roster):
    grant_operation(roster.person, "hr.view_people")
    page = roster.client.get("/api/v1/hr/people").json()
    row = next(item for item in page["items"] if item["person_id"] == roster.person.pk)
    detail = hr.person_detail(roster.actor, roster.person.pk)
    assert row["probation_status"] == "UNKNOWN"
    assert detail["probation_status"] == "UNKNOWN"
    assert row["conversion_date"] is None
    assert detail["conversion_date"] is None


@pytest.mark.parametrize("initial_stage", ["UNKNOWN", "PROBATION"])
def test_applied_conversion_changes_trial_stage_without_changing_employment_or_login(
    pipeline, initial_stage
):
    person = pipeline["person"]
    person.probation_status = initial_stage
    person.save(update_fields=["probation_status"])
    event = convert(pipeline)
    assert event.status == "PROCESSED"
    person.refresh_from_db()
    assert person.probation_status == "REGULAR"
    assert person.employment_status == "EMPLOYED"
    assert person.assignment_version == 2
    assert person.assignments.filter(status="ACTIVE", effective_to=None).count() == 1
    pipeline["user"].refresh_from_db()
    pipeline["grant"].refresh_from_db()
    assert pipeline["user"].is_active
    assert pipeline["grant"].is_active
    history = PersonLifecycleHistory.objects.get(person=person)
    assert history.details == {
        "probation_snapshot_version": 1,
        "before": {"probation_status": initial_stage},
        "after": {"probation_status": "REGULAR"},
    }


@pytest.mark.parametrize("change_status", ["APPLIED", "COMPENSATION_REQUIRED"])
def test_directory_conversion_date_ignores_unapplied_and_opaque_legacy_rows(roster, change_status):
    grant_operation(roster.person, "hr.view_people")
    person = roster.person
    today = timezone.localdate()
    ProbationConversion.objects.create(
        person=person, status="ACTIVE", conversion_date=today + timedelta(days=5)
    )
    ProbationConversion.objects.create(
        status="APPLIED", details={"person_id": person.pk, "conversion_date": "2099-01-01"}
    )
    change = PersonnelChange.objects.create(
        person=person,
        change_type="PROBATION_CONVERSION",
        status=change_status,
        applied_at=timezone.now(),
    )
    ProbationConversion.objects.create(
        person=person, change=change, status="APPLIED", conversion_date=today
    )
    detail = hr.person_detail(roster.actor, person.pk)
    assert detail["conversion_date"] == today
    assert detail["probation_status"] == "UNKNOWN"


@pytest.mark.parametrize("problem", ["missing_application", "wrong_person"])
def test_conversion_projection_requires_application_fact_for_the_same_person(roster, problem):
    grant_operation(roster.person, "hr.view_people")
    change = PersonnelChange.objects.create(
        person=roster.outsider if problem == "wrong_person" else roster.person,
        change_type="PROBATION_CONVERSION",
        status="APPLIED",
        applied_at=None if problem == "missing_application" else timezone.now(),
    )
    ProbationConversion.objects.create(
        person=roster.person, change=change, status="APPLIED", conversion_date=timezone.localdate()
    )
    assert hr.person_detail(roster.actor, roster.person.pk)["conversion_date"] is None


def test_conversion_history_preserves_recorded_stage_after_current_person_changes(pipeline):
    person = pipeline["person"]
    convert(pipeline)
    grant_operation(person, "hr.view_people")
    grant_operation(person, "hr.view_assignment_history")
    change = PersonnelChange.objects.get(person=person)
    person.refresh_from_db()
    person.probation_status = "PROBATION"
    person.save(update_fields=["probation_status"])
    detail = hr.personnel_change_detail(pipeline["user"], change.pk)
    assert detail["before"]["probation_status"] == "UNKNOWN"
    assert detail["after"]["probation_status"] == "REGULAR"
    assert detail["after"]["conversion_date"] == timezone.localdate()


def test_old_history_never_fills_trial_stage_from_current_person(roster):
    grant_operation(roster.person, "hr.view_people")
    grant_operation(roster.person, "hr.view_assignment_history")
    change = PersonnelChange.objects.create(
        person=roster.person, change_type="PROBATION_CONVERSION", status="APPLIED"
    )
    PersonLifecycleHistory.objects.create(
        person=roster.person,
        change=change,
        details={"before": {"probation_status": "PROBATION"}},
    )
    detail = hr.personnel_change_detail(roster.actor, change.pk)
    assert detail["before"]["probation_status"] is None
    assert detail["after"]["probation_status"] is None


def test_unapplied_conversion_record_does_not_look_like_applied_history(roster):
    grant_operation(roster.person, "hr.view_people")
    grant_operation(roster.person, "hr.view_assignment_history")
    change = PersonnelChange.objects.create(
        person=roster.person, change_type="PROBATION_CONVERSION", status="WAITING"
    )
    ProbationConversion.objects.create(
        person=roster.person, change=change, status="ACTIVE", conversion_date=timezone.localdate()
    )
    detail = hr.personnel_change_detail(roster.actor, change.pk)
    assert detail["after"]["conversion_date"] is None
    assert detail["result_available"] is False


@pytest.fixture
def confirmed_evidence(pipeline, settings):
    event = process(ingest(*signed_request()))
    now = timezone.now()
    policy = ApprovalExecutionPolicy.objects.create(
        config=pipeline["config"],
        enabled=True,
        enabled_types=["RESIGNATION"],
        started_at=now - timedelta(minutes=10),
        principal=pipeline["authority"].principal,
        valid_until=now + timedelta(days=1),
    )
    job = ApprovalExecutionJob.objects.create(
        config=pipeline["config"],
        policy=policy,
        instance_code=event.instance_code,
        approval_code=event.approval_code,
        state="RUNNING",
        source_created_at=now - timedelta(minutes=1),
        fence=uuid4(),
        lease_until=now + timedelta(minutes=1),
    )
    event.transport = "API_CONFIRMED"
    event.execution_job = job
    event.execution_policy_version = policy.version
    event.approval_created_at = job.source_created_at
    event.external_event_id = str(job.fence)
    event.worker_token = uuid4()
    event.lease_until = job.lease_until
    event.status = "PROCESSING"
    event.save()
    job.confirmed_event = event
    job.save()
    settings.FEISHU_APPROVAL_EXECUTION_ENABLED = True
    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    settings.FEISHU_HR_APP_ID = event.app_id
    settings.FEISHU_HR_APP_SECRET = "synthetic-secret"
    pipeline["config"].read_enabled = True
    pipeline["config"].save(update_fields=["read_enabled"])
    return ApprovalEvidence.objects.get(event=event), policy, job


def test_api_confirmed_execution_uses_policy_instead_of_directory_authority(confirmed_evidence):
    evidence, policy, job = confirmed_evidence
    config = policy.config
    config.authority_mode = "INITIALIZING"
    config.approval_enabled = False
    config.save()
    result = hr.stage_approval_change(evidence.pk)
    assert result.status == "WAITING"
    assert result.person_id == evidence.person_id


@pytest.mark.parametrize(
    "problem", ["policy_disabled", "worker_lease", "job_fence", "mapping", "authority"]
)
def test_api_confirmed_evidence_rechecks_live_authority(confirmed_evidence, problem):
    evidence, policy, job = confirmed_evidence
    if problem == "policy_disabled":
        policy.enabled = False
        policy.save()
    elif problem == "worker_lease":
        evidence.event.lease_until = timezone.now() - timedelta(seconds=1)
        evidence.event.save()
    elif problem == "job_fence":
        job.fence = uuid4()
        job.save(update_fields=["fence"])
    elif problem == "mapping":
        evidence.person_mapping.employee_no_snapshot = "wrong-employee"
        evidence.person_mapping.save()
    else:
        evidence.authority.is_active = False
        evidence.authority.save()
    with pytest.raises(PermissionDenied):
        hr.stage_approval_change(evidence.pk)


def test_http_evidence_still_requires_legacy_directory_authority(pipeline):
    event = process(ingest(*signed_request()))
    evidence = ApprovalEvidence.objects.get(event=event)
    event.worker_token = uuid4()
    event.lease_until = timezone.now() + timedelta(minutes=1)
    event.status = "PROCESSING"
    event.save()
    config = pipeline["config"]
    config.approval_enabled = False
    config.save()
    with pytest.raises(PermissionDenied):
        hr.stage_approval_change(evidence.pk)


@pytest.fixture
def manual_resume(confirmed_evidence, pipeline):
    evidence, policy, job = confirmed_evidence
    person = pipeline["person"]
    for operation in (
        "integration.configure_hr_approvals",
        "integration.view_approval_events",
        "hr.view_people",
    ):
        grant_operation(person, operation)
    change = PersonnelChange.objects.get(person=person)
    change.status, change.error_code = "REVIEW_REQUIRED", "approval_processing_blocked"
    change.save()
    command = ApprovalExecutionCommand.objects.create(
        policy=policy,
        actor=pipeline["user"],
        idempotency_key="explicit-retry",
        request_digest=hashlib.sha256(
            json.dumps({"retry": job.instance_code}, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest(),
        result={"job_id": job.pk, "state": "PENDING"},
    )
    evidence.event.details = {"execution_retry_command_id": command.pk}
    evidence.event.verified_at = timezone.now()
    evidence.event.save(update_fields=["details", "verified_at"])
    return evidence, change, command


def test_explicit_fresh_retry_can_resume_only_transient_future_hold(manual_resume):
    evidence, change, command = manual_resume
    cutoff = change.access_cutoff_at
    result = hr.resume_approval_change(evidence.pk, command.pk)
    assert result.status == "WAITING"
    assert result.error_code == ""
    assert result.access_cutoff_at == cutoff
    assert result.applied_at is None


@pytest.mark.parametrize("changes", [{"status": "INACTIVE"}, {"employment_status": "LEFT"}])
def test_retry_cannot_resume_an_inactive_or_departed_person(manual_resume, changes):
    evidence, change, command = manual_resume
    type(change.person).objects.filter(pk=change.person_id).update(**changes)
    with pytest.raises((PermissionDenied, HttpError)):
        hr.resume_approval_change(evidence.pk, command.pk)
    change.refresh_from_db()
    assert change.status == "REVIEW_REQUIRED"


@pytest.mark.parametrize(
    "problem", ["business_conflict", "version", "overdue", "old_command", "no_marker"]
)
def test_retry_never_resumes_business_conflict_or_stale_plan(manual_resume, problem):
    evidence, change, command = manual_resume
    if problem == "business_conflict":
        change.error_code = "approval_target_mapping_changed"
    elif problem == "version":
        change.expected_version += 1
    elif problem == "overdue":
        change.effective_at = timezone.now() - timedelta(seconds=1)
        change.access_cutoff_at = change.effective_at
    elif problem == "old_command":
        ApprovalExecutionCommand.objects.filter(pk=command.pk).update(
            created_at=change.created_at - timedelta(seconds=1)
        )
    else:
        evidence.event.details = {}
        evidence.event.save(update_fields=["details"])
    if problem not in {"old_command", "no_marker"}:
        # Keep this command newer than the hold when testing other guards.
        PersonnelChange.objects.filter(pk=change.pk).update(
            error_code=change.error_code,
            expected_version=change.expected_version,
            effective_at=change.effective_at,
            access_cutoff_at=change.access_cutoff_at,
        )
    with pytest.raises((PermissionDenied, HttpError)):
        hr.resume_approval_change(evidence.pk, command.pk)
    change.refresh_from_db()
    assert change.status == "REVIEW_REQUIRED"


def test_api_receipt_has_actual_subject_without_separate_metadata(confirmed_evidence, pipeline):
    evidence, policy, job = confirmed_evidence
    for operation in ("integration.view_approval_events", "hr.view_people"):
        grant_operation(pipeline["person"], operation, "department")
    page = integration.approval_display_page(pipeline["user"])
    assert page["count"] == 1
    assert page["items"][0]["person_id"] == pipeline["person"].pk
    assert page["items"][0]["latest_event_id"] == evidence.event_id


def test_api_subject_is_hidden_when_configuration_version_changes(confirmed_evidence, pipeline):
    evidence, policy, job = confirmed_evidence
    for operation in ("integration.view_approval_events", "hr.view_people"):
        grant_operation(pipeline["person"], operation, "department")
    policy.config.version += 1
    policy.config.save(update_fields=["version"])
    assert integration.approval_display_page(pipeline["user"])["count"] == 0


def test_execution_summary_uses_public_scoped_hr_history_only(confirmed_evidence, pipeline):
    evidence, policy, job = confirmed_evidence
    for operation in (
        "integration.view_approval_events",
        "hr.view_people",
        "hr.view_assignment_history",
    ):
        grant_operation(pipeline["person"], operation)
    change = PersonnelChange.objects.get(person=pipeline["person"])
    change.status, change.applied_at = "APPLIED", timezone.now()
    change.assignment = pipeline["assignment"]
    change.save()
    PersonLifecycleHistory.objects.create(
        person=change.person,
        change=change,
        status="APPLIED",
        before_employment_status="EMPLOYED",
        after_employment_status="LEFT",
        details={
            "private": "never-display-this",
            "probation_snapshot_version": 1,
            "before": {"probation_status": "UNKNOWN"},
            "after": {"probation_status": "UNKNOWN"},
        },
    )
    job.state = "APPLIED"
    job.save()
    result = integration.approval_display_detail(pipeline["user"], evidence.event.instance_code)
    assert result["applied_at"] == change.applied_at
    assert result["execution_before"]["employment_status"] == "EMPLOYED"
    assert result["execution_after"]["employment_status"] == "LEFT"
    assert result["execution_after"]["probation_status"] == "UNKNOWN"
    assert "never-display-this" not in str(result)


def test_waiting_resignation_shows_baseline_and_planned_status(pipeline, roster):
    from modules.hr.models import Person

    person = pipeline["person"]
    grant_operation(roster.person, "hr.view_people")
    grant_operation(roster.person, "hr.view_assignment_history")
    Person.objects.filter(pk=person.pk).update(
        employment_status="LEAVING", probation_status="REGULAR"
    )
    change = PersonnelChange.objects.create(
        person=person, change_type="RESIGNATION", status="WAITING"
    )
    detail = hr.personnel_change_detail(roster.actor, change.pk)
    assert detail["result_available"] is False
    assert detail["before"]["department_name"] == pipeline["assignment"].department_name_snapshot
    assert detail["before"]["employment_status"] == "LEAVING"
    assert detail["after"]["employment_status"] == "LEFT"
    assert detail["after"]["probation_status"] == "REGULAR"
