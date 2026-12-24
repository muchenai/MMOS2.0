import json
from dataclasses import replace
from datetime import timedelta
from importlib.util import find_spec

import httpx
import pytest
from django.utils import timezone

from modules.hr.models import PersonnelChange
from modules.integration.feishu.approval_client import FeishuApprovalClient
from modules.integration.models import IntegrationInboxEvent
from test_approval_inbox import approval_config, ingest  # noqa: F401
from test_approval_inbox import request as signed_request
from test_approval_lifecycle_pipeline import pipeline  # noqa: F401

OFFICIAL_FETCH = FeishuApprovalClient.fetch_instance


def test_execution_engine_exists():
    assert find_spec("modules.integration.use_cases.approval_execution"), (
        "missing trusted execution engine"
    )


@pytest.mark.parametrize("limit", [0, 101, True, "1", None])
def test_scan_and_recovery_reject_unbounded_or_coerced_limits(limit):
    from modules.integration.use_cases.approval_execution import (
        recover_approval_execution_jobs,
        scan_approval_execution_instances,
    )

    for operation in (recover_approval_execution_jobs, scan_approval_execution_instances):
        with pytest.raises(ValueError):
            operation(limit)


def test_disabled_runtime_never_reads_jobs_or_official_api(settings):
    from modules.integration.use_cases.approval_execution import (
        execute_approval_execution_job,
        queue_approval_execution_observation,
        recover_approval_execution_jobs,
        scan_approval_execution_instances,
    )

    settings.FEISHU_APPROVAL_EXECUTION_ENABLED = False
    assert execute_approval_execution_job(1) is None
    assert queue_approval_execution_observation(1) is None
    assert recover_approval_execution_jobs() == 0
    assert scan_approval_execution_instances() == 0


@pytest.fixture
def execution(request, settings, db):
    from modules.integration.feishu.approval_field_mapping import MAPPINGS
    from modules.integration.models import ApprovalExecutionPolicy

    context = request.getfixturevalue("pipeline")
    config = context["config"]
    config.read_enabled = True
    config.save(update_fields=["read_enabled"])
    settings.FEISHU_APPROVAL_EXECUTION_ENABLED = True
    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    settings.FEISHU_HR_APP_ID = config.app_id
    settings.FEISHU_HR_APP_SECRET = "synthetic-secret"
    settings.FEISHU_HR_EVENT_ENCRYPT_KEY = settings.FEISHU_EVENT_ENCRYPT_KEY
    settings.FEISHU_HR_EVENT_VERIFICATION_TOKEN = settings.FEISHU_EVENT_VERIFICATION_TOKEN
    policy = ApprovalExecutionPolicy.objects.create(
        config=config,
        enabled=True,
        enabled_types=["RESIGNATION"],
        started_at=timezone.now() - timedelta(minutes=10),
        valid_until=timezone.now() + timedelta(days=20),
        principal=context["authority"].principal,
    )
    # Keep default future resignation plans well past midnight so retry-clock
    # advancement never crosses access_cutoff_at during 23:52-23:59 CST runs.
    future_last_workday = timezone.localdate() + timedelta(days=2)
    context["remote"]["detail"] = replace(
        context["remote"]["detail"],
        start_time=timezone.now() - timedelta(minutes=5),
        controls=(
            {
                "id": MAPPINGS["RESIGNATION"].fields["last_workday"],
                "type": "date",
                "value": f"{future_last_workday.isoformat()}T00:00:00+08:00",
            },
        ),
    )
    return {**context, "policy": policy}


def job_for(execution):
    from modules.integration.models import ApprovalExecutionJob

    return ApprovalExecutionJob.objects.create(
        policy=execution["policy"],
        config=execution["config"],
        instance_code="instance-1",
        approval_code=execution["remote"]["detail"].approval_code,
    )


def run(job):
    from modules.integration.use_cases.approval_execution import execute_approval_execution_job

    execute_approval_execution_job(job.pk)
    job.refresh_from_db()
    return job


@pytest.mark.parametrize(
    "state", ["RUNNING", "BEFORE_CUTOFF", "REVIEW_REQUIRED", "CANCELED", "COMPENSATION_REQUIRED"]
)
def test_public_enqueue_rejects_unsafe_states(execution, monkeypatch, state):
    from modules.integration.use_cases import approval_execution

    job = job_for(execution)
    job.state = state
    job.save()

    def forbidden(*args):
        raise AssertionError("unsafe job must not enter queue")

    monkeypatch.setattr(
        "modules.integration.tasks.execute_approval_execution_job_task.delay", forbidden
    )
    assert callable(getattr(approval_execution, "enqueue_approval_execution_job", None))
    approval_execution.enqueue_approval_execution_job(job.pk)
    job.refresh_from_db()
    assert job.enqueue_attempts == 0


def test_broker_exhaustion_becomes_failed_and_explicit_reset_can_publish_again(
    execution, monkeypatch
):
    from modules.integration.use_cases.approval_execution import enqueue_approval_execution_job

    job = job_for(execution)

    def unavailable(*args):
        raise ConnectionError("private broker connection")

    monkeypatch.setattr(
        "modules.integration.tasks.execute_approval_execution_job_task.delay", unavailable
    )
    for _ in range(4):
        enqueue_approval_execution_job(job.pk)
    job.refresh_from_db()
    assert job.state == "FAILED"
    assert job.enqueue_attempts == 4 and job.next_attempt_at is None
    assert job.error_code == "approval_execution_queue_unavailable"
    assert job.last_checked_at is not None
    enqueue_approval_execution_job(job.pk)
    job.refresh_from_db()
    assert job.enqueue_attempts == 4
    job.state, job.enqueue_attempts = "PENDING", 0
    job.next_attempt_at = timezone.now()
    job.save()
    monkeypatch.setattr(
        "modules.integration.tasks.execute_approval_execution_job_task.delay", lambda *a: None
    )
    enqueue_approval_execution_job(job.pk)
    job.refresh_from_db()
    assert job.state == "PENDING" and job.enqueue_attempts == 1


def test_ambiguous_publish_failure_does_not_overwrite_completed_worker(execution, monkeypatch):
    from modules.integration.models import ApprovalExecutionJob
    from modules.integration.use_cases.approval_execution import enqueue_approval_execution_job

    job = job_for(execution)
    job.enqueue_attempts = 3
    job.save()

    def delivered_then_timeout(*args):
        ApprovalExecutionJob.objects.filter(pk=job.pk).update(state="APPLIED", attempt_count=1)
        raise ConnectionError("private broker timeout")

    monkeypatch.setattr(
        "modules.integration.tasks.execute_approval_execution_job_task.delay",
        delivered_then_timeout,
    )
    enqueue_approval_execution_job(job.pk)
    job.refresh_from_db()
    assert job.state == "APPLIED" and job.error_code == ""


def test_explicit_retry_command_marker_is_not_reused_by_later_automatic_poll(
    execution, monkeypatch
):
    from modules.integration.models import ApprovalExecutionCommand
    from modules.integration.use_cases.approval_execution_policy import _digest

    execution["remote"]["detail"] = replace(execution["remote"]["detail"], status="PENDING")
    job = job_for(execution)
    command = ApprovalExecutionCommand.objects.create(
        policy=job.policy,
        actor=execution["user"],
        idempotency_key="explicit-retry",
        request_digest=_digest({"retry": job.instance_code}),
        result={"job_id": job.pk, "state": "PENDING"},
    )
    job = run(job)
    assert job.state == "PENDING_APPROVAL", job.error_code
    assert job.confirmed_event.details == {"execution_retry_command_id": command.pk}
    next_poll = job.next_attempt_at
    monkeypatch.setattr(timezone, "now", lambda: next_poll)
    job = run(job)
    assert job.state == "PENDING_APPROVAL", job.error_code
    assert job.confirmed_event.details == {}


def test_manual_retry_marker_survives_transient_failures_within_same_round(execution, monkeypatch):
    from modules.integration.feishu.approval_client import ApprovalReadError
    from modules.integration.models import ApprovalExecutionCommand
    from modules.integration.use_cases.approval_execution_policy import _digest

    detail = replace(execution["remote"]["detail"], status="PENDING")
    job = job_for(execution)
    command = ApprovalExecutionCommand.objects.create(
        policy=job.policy,
        actor=execution["user"],
        idempotency_key="retry-with-transient-read",
        request_digest=_digest({"retry": job.instance_code}),
        result={"job_id": job.pk, "state": "PENDING"},
    )
    reads = []

    def transient_second_read(*args):
        reads.append(True)
        if len(reads) == 2:
            raise ApprovalReadError("approval_read_unavailable", retryable=True)
        return detail

    monkeypatch.setattr(FeishuApprovalClient, "fetch_instance", transient_second_read)
    job = run(job)
    assert job.state == "FAILED" and job.next_attempt_at
    next_attempt = job.next_attempt_at
    monkeypatch.setattr(timezone, "now", lambda: next_attempt)
    job = run(job)
    assert job.state == "PENDING_APPROVAL", job.error_code
    assert job.confirmed_event.details == {"execution_retry_command_id": command.pk}


@pytest.mark.parametrize("failed_read", [1, 2])
def test_explicit_retry_resumes_transiently_held_future_plan_after_fresh_reads(
    execution, monkeypatch, failed_read
):
    from django.contrib.auth.models import Permission
    from django.contrib.contenttypes.models import ContentType

    from granular_helpers import grant_operation
    from modules.hr.models import PersonLifecycleHistory, Resignation
    from modules.integration import services
    from modules.integration.feishu.approval_client import ApprovalReadError
    from modules.integration.models import IntegrationSyncBatch

    job = run(job_for(execution))
    assert job.state == "WAITING", job.error_code
    change = PersonnelChange.objects.get()
    cutoff = change.access_cutoff_at
    original_receipt = job.confirmed_event_id
    clock = [job.next_attempt_at]
    monkeypatch.setattr(timezone, "now", lambda: clock[0])
    reads = []
    detail = execution["remote"]["detail"]
    # failed_read=2 模拟远端内容发生变化后进入二次官方核验且第二次读取瞬时失败的场景
    recheck_detail = (
        replace(detail, end_time=(detail.end_time or detail.start_time) + timedelta(seconds=1))
        if failed_read == 2
        else detail
    )

    def fail_recheck(*args):
        reads.append(True)
        if len(reads) % failed_read == 0:
            raise ApprovalReadError("approval_read_unavailable", retryable=True)
        return recheck_detail

    monkeypatch.setattr(FeishuApprovalClient, "fetch_instance", fail_recheck)
    for attempt in range(1, 5):
        job = run(job)
        change.refresh_from_db()
        assert change.access_cutoff_at == cutoff
        if attempt < 4:
            assert change.status == "WAITING" and job.next_attempt_at is not None
            clock[0] = job.next_attempt_at
    assert len(reads) == 4 * failed_read
    assert job.state == "FAILED" and job.next_attempt_at is None
    assert change.status == "REVIEW_REQUIRED" and change.error_code == "approval_processing_blocked"
    if failed_read == 1:
        assert job.confirmed_event_id == original_receipt
        assert job.confirmed_event.status == "PROCESSED"
    else:
        assert job.confirmed_event.status == "FAILED"
        assert job.confirmed_event.next_attempt_at is None
    assert not Resignation.objects.exists()
    Permission.objects.get_or_create(
        content_type=ContentType.objects.get_for_model(IntegrationSyncBatch),
        codename="view_approval_events",
        defaults={"name": "查看人事审批事件"},
    )
    for permission in (
        "integration.configure_hr_approvals",
        "integration.view_approval_events",
        "hr.view_people",
    ):
        grant_operation(execution["person"], permission)
    clock[0] += timedelta(seconds=1)
    services.retry_approval_execution(
        execution["user"], job.instance_code, {"idempotency_key": "recover-transient-hold"}
    )
    monkeypatch.setattr(FeishuApprovalClient, "fetch_instance", lambda *a: detail)
    job = run(job)
    change.refresh_from_db()
    assert job.state == "WAITING", job.error_code
    assert change.status == "WAITING" and change.error_code == ""
    assert change.effective_at == job.effective_at
    assert change.access_cutoff_at == cutoff == job.effective_at
    clock[0] = cutoff
    assert run(job).state == "APPLIED"
    clock[0] = job.next_attempt_at
    assert run(job).state == "APPLIED"
    assert Resignation.objects.filter(change=change).count() == 1
    assert PersonLifecycleHistory.objects.filter(change=change).count() == 1


@pytest.mark.parametrize("failure", ["broker", "lost_delivery", "expired_worker", "read_denied"])
def test_terminal_execution_holds_only_the_waiting_plan_once(execution, monkeypatch, failure):
    from modules.audit.models import BusinessOperation
    from modules.integration import services
    from modules.integration.feishu.approval_client import ApprovalReadError
    from modules.integration.use_cases import approval_execution as flow

    job = run(job_for(execution))
    change = PersonnelChange.objects.get()
    cutoff = change.access_cutoff_at
    clock = [job.next_attempt_at]
    monkeypatch.setattr(timezone, "now", lambda: clock[0])

    if failure == "read_denied":

        def denied(*args):
            raise ApprovalReadError("approval_read_not_configured")

        monkeypatch.setattr(FeishuApprovalClient, "fetch_instance", denied)
        assert run(job).state == "REVIEW_REQUIRED"
    else:

        def publish(*args):
            if failure == "broker":
                raise ConnectionError("broker unavailable")

        monkeypatch.setattr(
            "modules.integration.tasks.execute_approval_execution_job_task.delay", publish
        )
        job.enqueue_attempts = flow.MAX_ATTEMPTS - 1
        job.save(update_fields=["enqueue_attempts"])
        services.enqueue_approval_execution_job(job.pk)
        if failure == "expired_worker":
            assert flow._claim(job.pk).state == "RUNNING"
        if failure != "broker":
            services.recover_approval_execution_jobs()
            change.refresh_from_db()
            assert change.status == "WAITING"
            clock[0] += timedelta(seconds=flow.LEASE_SECONDS + 1)
            services.recover_approval_execution_jobs()
        job.refresh_from_db()
        assert job.state == "FAILED"

    assert job.next_attempt_at is None
    assert services.recover_approval_execution_jobs() == 0
    change.refresh_from_db()
    assert (change.status, change.error_code) == ("REVIEW_REQUIRED", "approval_processing_blocked")
    assert change.access_cutoff_at == cutoff and change.applied_at is None
    assert job.confirmed_event.status == "PROCESSED"
    assert BusinessOperation.objects.filter(action="lifecycle.processing_blocked").count() == 1


@pytest.mark.parametrize("creation", [None, "old"])
def test_unknown_or_before_activation_creation_never_creates_hr(execution, creation):
    start = None if creation is None else execution["policy"].started_at - timedelta(milliseconds=1)
    execution["remote"]["detail"] = replace(execution["remote"]["detail"], start_time=start)
    job = run(job_for(execution))
    assert job.state == ("REVIEW_REQUIRED" if creation is None else "BEFORE_CUTOFF")
    assert not PersonnelChange.objects.exists()
    assert not IntegrationInboxEvent.objects.filter(transport="API_CONFIRMED").exists()


def test_confirmed_approval_stages_future_plan_without_directory_authority(execution):
    config = execution["config"]
    config.approval_enabled, config.authority_mode = False, "INITIALIZING"
    config.save()
    job = run(job_for(execution))
    assert job.state == "WAITING", job.error_code
    assert job.source_created_at == execution["remote"]["detail"].start_time
    assert job.confirmed_event.transport == "API_CONFIRMED"
    assert job.confirmed_event.status == "PROCESSED"
    assert PersonnelChange.objects.get().status == "WAITING"


def test_revoked_hr_read_gate_prevents_official_reads_and_execution_claim(execution, monkeypatch):
    execution["config"].read_enabled = False
    execution["config"].save(update_fields=["read_enabled"])

    def forbidden(*args):
        raise AssertionError("HR read permission was revoked")

    monkeypatch.setattr(FeishuApprovalClient, "fetch_instance", forbidden)
    job = run(job_for(execution))
    assert job.state == "PENDING" and job.attempt_count == 0
    assert not IntegrationInboxEvent.objects.filter(transport="API_CONFIRMED").exists()


def test_manual_retry_metadata_does_not_change_legacy_http_processing(execution):
    from modules.integration import services

    event = ingest(*signed_request())
    event.details = []
    event.save(update_fields=["details"])
    services.process_approval_inbox_event(event.pk)
    event.refresh_from_db()
    assert event.status == "PROCESSED"
    assert PersonnelChange.objects.get().status == "WAITING"


def test_due_scan_skips_dedicated_plans_before_taking_the_limit(execution, monkeypatch):
    from modules.hr import services as hr
    from modules.hr.models import Resignation
    from modules.iam.models import IntegrationAuthorityGrant
    from modules.integration import services
    from test_approval_transfer_pipeline import configure

    # A single earlier dedicated plan fills a one-item page, even if its job has stopped.
    resignation = execution["remote"]["detail"]
    configure(execution, effective_day=timezone.localdate() + timedelta(days=1))
    execution["policy"].enabled_types = ["POSITION_TRANSFER"]
    execution["policy"].save(update_fields=["enabled_types"])
    job = run(job_for(execution))
    assert job.state == "WAITING"
    dedicated = PersonnelChange.objects.get(source_event=job.confirmed_event)
    job.state, job.next_attempt_at = "FAILED", None
    job.save(update_fields=["state", "next_attempt_at"])

    base = execution["authority"]
    IntegrationAuthorityGrant.objects.create(
        principal=base.principal,
        app_id=base.app_id,
        tenant_key=base.tenant_key,
        company=base.company,
        operation="RESIGNATION",
        valid_until=base.valid_until,
    )
    execution["remote"]["detail"] = replace(resignation, instance_code="ordinary")
    ordinary = ingest(*signed_request(instance_code="ordinary"))
    services.process_approval_inbox_event(ordinary.pk)
    change = PersonnelChange.objects.get(source_event=ordinary)
    assert dedicated.effective_at < change.effective_at
    monkeypatch.setattr(timezone, "now", lambda: change.effective_at)
    assert hr.due_approval_event_ids(limit=1) == [ordinary.pk]
    assert services.process_due_approval_changes() == 1
    assert services.process_due_approval_changes() == 0
    change.refresh_from_db()
    dedicated.refresh_from_db()
    job.refresh_from_db()
    assert change.status == "APPLIED" and Resignation.objects.get().change_id == change.pk
    assert dedicated.status == "WAITING" and job.state == "FAILED"


def test_old_observation_stays_immutable_and_is_never_enqueued(execution, monkeypatch):
    from modules.integration.use_cases.approval_execution import (
        queue_approval_execution_observation,
    )

    event = ingest(*signed_request())
    IntegrationInboxEvent.objects.filter(pk=event.pk).update(
        transport="SDK_WEBSOCKET",
        status="OBSERVED",
        created_at=execution["policy"].started_at - timedelta(seconds=1),
    )
    assert queue_approval_execution_observation(event.pk) is None
    event.refresh_from_db()
    assert (event.status, event.transport) == ("OBSERVED", "SDK_WEBSOCKET")
    assert not execution["policy"].jobs.exists()


def test_new_observation_queues_independent_confirmed_receipt_after_commit(
    execution, django_capture_on_commit_callbacks
):
    from modules.integration.use_cases.approval_execution import (
        queue_approval_execution_observation,
    )

    event = ingest(*signed_request())
    IntegrationInboxEvent.objects.filter(pk=event.pk).update(
        transport="SDK_WEBSOCKET", status="OBSERVED"
    )
    with django_capture_on_commit_callbacks(execute=True):
        job = queue_approval_execution_observation(event.pk)
    job.refresh_from_db()
    event.refresh_from_db()
    assert job.state == "WAITING", job.error_code
    assert (event.transport, event.status, event.attempt_count) == ("SDK_WEBSOCKET", "OBSERVED", 0)
    assert job.confirmed_event_id != event.pk
    assert PersonnelChange.objects.get().source_event_id == job.confirmed_event_id


def test_creation_cutoff_is_rechecked_after_second_official_read(execution, monkeypatch):
    good = execution["remote"]["detail"]
    reads = iter(
        [good, replace(good, start_time=execution["policy"].started_at - timedelta(days=1))]
    )
    monkeypatch.setattr(
        "modules.integration.feishu.approval_client.FeishuApprovalClient.fetch_instance",
        lambda *args: next(reads),
    )
    job = run(job_for(execution))
    assert job.state == "REVIEW_REQUIRED"
    assert not PersonnelChange.objects.exists()


def test_upstream_failure_is_bounded_and_stale_worker_does_not_create_event(execution, monkeypatch):
    from modules.integration.feishu.approval_client import ApprovalReadError

    def failed(*args):
        raise ApprovalReadError("approval_read_unavailable", retryable=True)

    monkeypatch.setattr(
        "modules.integration.feishu.approval_client.FeishuApprovalClient.fetch_instance", failed
    )
    job = run(job_for(execution))
    assert job.state == "FAILED" and job.next_attempt_at and job.round_attempt_count == 1
    for _ in range(3):
        job.next_attempt_at = timezone.now() - timedelta(seconds=1)
        job.save()
        run(job)
    assert job.round_attempt_count == 4 and job.next_attempt_at is None
    assert not PersonnelChange.objects.exists()


@pytest.mark.parametrize("state", ["RUNNING", "PENDING_APPROVAL"])
def test_recovery_reclaims_expired_lease_or_due_pending_job(execution, state):
    from uuid import uuid4

    from modules.integration.use_cases.approval_execution import recover_approval_execution_jobs

    job = job_for(execution)
    job.state, job.fence = state, uuid4() if state == "RUNNING" else None
    job.lease_until = timezone.now() - timedelta(seconds=1) if state == "RUNNING" else None
    job.next_attempt_at = timezone.now() - timedelta(seconds=1)
    job.attempt_count = job.round_attempt_count = 1
    job.save()
    assert recover_approval_execution_jobs() == 1
    job.refresh_from_db()
    assert job.state == "WAITING", job.error_code
    assert job.attempt_count == 2 and job.fence is None and job.lease_until is None
    assert PersonnelChange.objects.count() == 1


@pytest.mark.parametrize("published,claimed", [(0, 4), (3, 4), (4, 3), (4, 4)])
def test_recovery_exhaustion_is_persistent_and_does_not_reenqueue(execution, published, claimed):
    from uuid import uuid4

    from modules.integration.use_cases.approval_execution import recover_approval_execution_jobs

    job = job_for(execution)
    job.state, job.fence = "RUNNING", uuid4()
    job.lease_until = timezone.now() - timedelta(seconds=1)
    job.enqueue_attempts = published
    job.attempt_count = job.round_attempt_count = claimed
    job.save()
    assert recover_approval_execution_jobs() == 0
    job.refresh_from_db()
    assert job.state == "FAILED" and job.error_code == "approval_retry_exhausted"
    assert job.fence is None and job.next_attempt_at is None
    assert not PersonnelChange.objects.exists()


def test_expired_manual_retry_does_not_authorize_next_automatic_round(execution):
    from modules.integration.models import ApprovalExecutionCommand
    from modules.integration.use_cases.approval_execution import recover_approval_execution_jobs
    from modules.integration.use_cases.approval_execution_policy import _digest

    job = job_for(execution)
    ApprovalExecutionCommand.objects.create(
        policy=job.policy,
        actor=execution["user"],
        idempotency_key="manual-lost",
        request_digest=_digest({"retry": job.instance_code}),
        result={"job_id": job.pk, "state": "PENDING"},
    )
    job.state, job.enqueue_attempts = "RUNNING", 4
    job.lease_until = timezone.now() - timedelta(seconds=1)
    job.save()
    recover_approval_execution_jobs()
    job.refresh_from_db()
    assert job.state == "FAILED"
    execution["remote"]["detail"] = replace(execution["remote"]["detail"], status="PENDING")
    job.state, job.enqueue_attempts = "PENDING", 0
    job.save()
    job = run(job)
    assert job.state == "PENDING_APPROVAL"
    assert "execution_retry_command_id" not in job.confirmed_event.details


@pytest.mark.parametrize("outcome", ["crash", "transient", "success"])
def test_last_publish_after_broker_loss_has_a_recovery_path(execution, monkeypatch, outcome):
    from modules.integration.use_cases import approval_execution as flow
    from modules.integration.use_cases.approval_execution_policy import _retryable

    job = job_for(execution)
    queue = []
    destination = "modules.integration.tasks.execute_approval_execution_job_task.delay"

    def unavailable(*args):
        raise ConnectionError("broker unavailable")

    monkeypatch.setattr(destination, unavailable)
    flow.enqueue_approval_execution_job(job.pk)
    monkeypatch.setattr(destination, queue.append)
    for _ in range(2):
        assert flow.recover_approval_execution_jobs() == 1
        active = flow._claim(queue.pop())
        flow._finish(active, "FAILED", "approval_read_unavailable", retry=True)
        job.refresh_from_db()
        assert job.next_attempt_at is not None
        job.next_attempt_at = timezone.now() - timedelta(seconds=1)
        job.save(update_fields=["next_attempt_at"])

    assert flow.recover_approval_execution_jobs() == 1
    assert queue.pop() == job.pk
    if outcome == "success":
        run(job)
        assert job.state == "WAITING" and job.attempt_count == 3
        assert job.enqueue_attempts == job.round_attempt_count == 0
        assert PersonnelChange.objects.count() == 1
        return

    active = flow._claim(job.pk)
    assert (active.enqueue_attempts, active.round_attempt_count) == (4, 3)
    if outcome == "crash":
        assert flow.recover_approval_execution_jobs() == 0
        job.refresh_from_db()
        assert job.state == "RUNNING" and job.fence == active.fence
        job.lease_until = timezone.now() - timedelta(seconds=1)
        job.save(update_fields=["lease_until"])
    else:
        flow._finish(active, "FAILED", "approval_read_unavailable", retry=True)
    assert flow.recover_approval_execution_jobs() == 0
    job.refresh_from_db()
    assert job.state == "FAILED" and _retryable(job)
    assert job.lease_until is job.fence is job.next_attempt_at is None
    assert not queue and not PersonnelChange.objects.exists()


def test_lost_final_delivery_allows_claim_time_then_becomes_retryable(execution, monkeypatch):
    from modules.integration.use_cases import approval_execution as flow
    from modules.integration.use_cases.approval_execution_policy import _retryable

    job = job_for(execution)
    job.enqueue_attempts = 3
    job.save()
    queue = []
    monkeypatch.setattr(
        "modules.integration.tasks.execute_approval_execution_job_task.delay", queue.append
    )
    flow.enqueue_approval_execution_job(job.pk)
    assert flow.recover_approval_execution_jobs() == 0
    job.refresh_from_db()
    assert job.state == "PENDING" and queue == [job.pk]
    later = job.updated_at + timedelta(seconds=flow.LEASE_SECONDS + 1)
    monkeypatch.setattr(timezone, "now", lambda: later)
    assert flow.recover_approval_execution_jobs() == 0
    job.refresh_from_db()
    assert job.state == "FAILED" and _retryable(job)
    assert job.next_attempt_at is None and job.attempt_count == 0
    assert flow._claim(queue.pop()) is None


def test_persisted_source_creation_time_cannot_change_between_rechecks(execution):
    job = job_for(execution)
    job.source_created_at = execution["remote"]["detail"].start_time - timedelta(seconds=1)
    job.save()
    job = run(job)
    assert job.state == "REVIEW_REQUIRED"
    assert job.error_code == "approval_creation_time_changed"
    assert not IntegrationInboxEvent.objects.filter(transport="API_CONFIRMED").exists()


def test_failed_scan_keeps_watermark_and_retries_same_page(execution, monkeypatch):
    from modules.integration.feishu.approval_client import ApprovalInstancePage, ApprovalReadError
    from modules.integration.use_cases.approval_execution import scan_approval_execution_instances

    calls = []

    def first_page(*args, **kwargs):
        calls.append(kwargs)
        assert kwargs["page_size"] == 1
        return ApprovalInstancePage(("instance-1",), True, "second-page")

    monkeypatch.setattr(
        "modules.integration.feishu.approval_client.FeishuApprovalClient.list_instances", first_page
    )
    assert scan_approval_execution_instances(limit=1) == 1
    policy = execution["policy"]
    policy.refresh_from_db()
    assert policy.scan_cursor_at is None
    assert policy.scan_state["page_token"] == "second-page"

    def unavailable(*args, **kwargs):
        calls.append(kwargs)
        raise ApprovalReadError("approval_read_unavailable", retryable=True)

    monkeypatch.setattr(
        "modules.integration.feishu.approval_client.FeishuApprovalClient.list_instances",
        unavailable,
    )
    assert scan_approval_execution_instances(limit=1) == 0
    policy.refresh_from_db()
    assert policy.scan_cursor_at is None
    assert policy.scan_state["page_token"] == "second-page"
    assert calls[1]["page_token"] == "second-page"
    assert policy.last_scan_error == "approval_read_unavailable"
    monkeypatch.setattr(
        "modules.integration.feishu.approval_client.FeishuApprovalClient.list_instances",
        lambda *a, **k: ApprovalInstancePage((), False, None),
    )
    scan_approval_execution_instances(limit=1)
    policy.refresh_from_db()
    assert policy.scan_cursor_at and policy.scan_state == {}


def test_policy_change_during_official_read_cannot_publish_confirmed_event(execution, monkeypatch):
    from modules.integration.models import ApprovalExecutionPolicy

    def paused(*args):
        ApprovalExecutionPolicy.objects.filter(pk=execution["policy"].pk).update(enabled=False)
        return execution["remote"]["detail"]

    monkeypatch.setattr(
        "modules.integration.feishu.approval_client.FeishuApprovalClient.fetch_instance", paused
    )
    run(job_for(execution))
    assert not IntegrationInboxEvent.objects.filter(transport="API_CONFIRMED").exists()
    assert not PersonnelChange.objects.exists()


def test_current_scan_window_overlaps_to_catch_delayed_index_visibility(execution, monkeypatch):
    from modules.integration.feishu.approval_client import ApprovalInstancePage
    from modules.integration.use_cases.approval_execution import scan_approval_execution_instances

    now = timezone.now()
    monkeypatch.setattr(timezone, "now", lambda: now)
    monkeypatch.setattr(
        "modules.integration.feishu.approval_client.FeishuApprovalClient.list_instances",
        lambda *a, **k: ApprovalInstancePage((), False, None),
    )
    scan_approval_execution_instances()
    execution["policy"].refresh_from_db()
    assert execution["policy"].scan_cursor_at == now - timedelta(minutes=5)


def test_expired_job_fence_cannot_publish_after_network_return(execution, monkeypatch):
    from uuid import uuid4

    from modules.integration.models import ApprovalExecutionJob

    job = job_for(execution)

    def superseded(*args):
        ApprovalExecutionJob.objects.filter(pk=job.pk).update(fence=uuid4())
        return execution["remote"]["detail"]

    monkeypatch.setattr(
        "modules.integration.feishu.approval_client.FeishuApprovalClient.fetch_instance", superseded
    )
    run(job)
    assert not IntegrationInboxEvent.objects.filter(transport="API_CONFIRMED").exists()
    assert not PersonnelChange.objects.exists()


def test_old_confirmation_cannot_execute_under_renewed_job_fence(execution, monkeypatch):
    from uuid import uuid4

    from modules.integration.models import ApprovalExecutionJob

    job = job_for(execution)
    reads = []

    def renewed(*args):
        reads.append(True)
        if len(reads) == 2:
            ApprovalExecutionJob.objects.filter(pk=job.pk).update(fence=uuid4())
        return execution["remote"]["detail"]

    monkeypatch.setattr(
        "modules.integration.feishu.approval_client.FeishuApprovalClient.fetch_instance", renewed
    )
    run(job)
    assert len(reads) == 2
    assert not PersonnelChange.objects.exists()


def test_due_job_applies_once_after_fresh_read_and_revocation_requires_compensation(
    execution, monkeypatch
):
    job = run(job_for(execution))
    assert job.state == "WAITING", job.error_code
    change = PersonnelChange.objects.get()
    monkeypatch.setattr(timezone, "now", lambda: change.effective_at)
    job = run(job)
    assert job.state == "APPLIED", job.error_code
    execution["person"].refresh_from_db()
    assert execution["person"].employment_status == "LEFT"
    count = IntegrationInboxEvent.objects.filter(transport="API_CONFIRMED").count()
    run(job)
    assert IntegrationInboxEvent.objects.filter(transport="API_CONFIRMED").count() == count
    execution["remote"]["detail"] = replace(execution["remote"]["detail"], status="CANCELED")
    monkeypatch.setattr(timezone, "now", lambda: change.effective_at + timedelta(minutes=10))
    job = run(job)
    assert job.state == "COMPENSATION_REQUIRED", job.error_code
    execution["user"].refresh_from_db()
    assert not execution["user"].is_active


def test_authority_revoked_on_future_recheck_holds_plan_for_review(execution, monkeypatch):
    job = run(job_for(execution))
    assert job.state == "WAITING", job.error_code
    execution["authority"].is_active = False
    execution["authority"].save()
    check_at = job.next_attempt_at
    monkeypatch.setattr(timezone, "now", lambda: check_at)
    job = run(job)
    assert job.state == "REVIEW_REQUIRED"
    assert PersonnelChange.objects.get().status == "REVIEW_REQUIRED"


def test_confirmed_probation_conversion_applies_independent_trial_stage(execution):
    from modules.integration.feishu.approval_field_mapping import MAPPINGS

    mapping = MAPPINGS["PROBATION_CONVERSION"]
    execution["authority"].operation = "PROBATION_CONVERSION"
    execution["authority"].save()
    execution["policy"].enabled_types = ["PROBATION_CONVERSION"]
    execution["policy"].save()
    execution["remote"]["detail"] = replace(
        execution["remote"]["detail"],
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
    job = run(job_for(execution))
    assert job.state == "APPLIED", job.error_code
    execution["person"].refresh_from_db()
    assert execution["person"].probation_status == "REGULAR"
    assert execution["person"].employment_status == "EMPLOYED"


def test_confirmed_transfer_uses_explicit_targets_and_preserves_assignment_history(execution):
    from test_approval_transfer_pipeline import configure

    _, department, position = configure(execution)
    execution["policy"].enabled_types = ["POSITION_TRANSFER"]
    execution["policy"].save()
    job = run(job_for(execution))
    assert job.state == "APPLIED", job.error_code
    execution["person"].refresh_from_db()
    execution["assignment"].refresh_from_db()
    assert execution["person"].organization_id == department.pk
    assert execution["person"].position_id == position.pk
    assert execution["assignment"].status == "CLOSED"


def test_runtime_late_resignation_is_rejudged_at_current_time(execution):
    from modules.integration.feishu.approval_field_mapping import MAPPINGS

    old_date = timezone.localdate() - timedelta(days=3)
    execution["remote"]["detail"] = replace(
        execution["remote"]["detail"],
        controls=(
            {
                "id": MAPPINGS["RESIGNATION"].fields["last_workday"],
                "type": "date",
                "value": f"{old_date}T00:00:00+08:00",
            },
        ),
    )
    job = run(job_for(execution))
    assert job.state == "APPLIED", job.error_code
    assert PersonnelChange.objects.get().access_cutoff_at is not None
    execution["person"].refresh_from_db()
    assert execution["person"].employment_status == "LEFT"


def test_job_uses_two_authenticated_official_reads_with_real_orm(execution, monkeypatch):
    requests = []
    detail = execution["remote"]["detail"]

    def handle(request):
        requests.append(request)
        if request.url.path.endswith("tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "synthetic-token"})
        assert request.url.host == "open.feishu.cn"
        assert request.headers["authorization"] == "Bearer synthetic-token"
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": dict(
                    instance_code=detail.instance_code,
                    approval_code=detail.approval_code,
                    open_id=detail.initiator_open_id,
                    status=detail.status,
                    reverted=False,
                    start_time=str(int(detail.start_time.timestamp() * 1000)),
                    form=json.dumps(detail.controls),
                ),
            },
        )

    original_init = FeishuApprovalClient.__init__

    def init(client, *args, **kwargs):
        original_init(client, httpx.MockTransport(handle), **kwargs)

    monkeypatch.setattr(FeishuApprovalClient, "__init__", init)
    monkeypatch.setattr(FeishuApprovalClient, "fetch_instance", OFFICIAL_FETCH)
    job = run(job_for(execution))
    assert job.state == "WAITING", job.error_code
    assert len(requests) == 4
    assert job.confirmed_event.details == {}


def _personal_info(execution, changes, *, instance="instance-1", end=None, **fields):
    from modules.integration.feishu.approval_field_mapping import MAPPINGS

    mapping = MAPPINGS["PERSONAL_INFO_CHANGE"]
    now = timezone.now()
    authority, policy = execution["authority"], execution["policy"]
    authority.operation = mapping.approval_type
    authority.save(update_fields=["operation"])
    policy.enabled_types = [mapping.approval_type]
    policy.personal_info_started_at = policy.started_at
    policy.save(update_fields=["enabled_types", "personal_info_started_at"])
    execution["remote"]["detail"] = replace(
        execution["remote"]["detail"],
        instance_code=instance,
        approval_code=mapping.approval_code,
        status="APPROVED",
        end_time=end or now - timedelta(minutes=1),
        controls=tuple(
            {"id": mapping.fields[key], "value": value}
            for key, value in {"change_types": changes, **fields}.items()
        ),
    )
    return policy.jobs.get_or_create(
        config=execution["config"], instance_code=instance, approval_code=mapping.approval_code
    )[0]


def test_personal_information_approved_once_and_old_delivery_cannot_overwrite(
    execution, monkeypatch
):
    from granular_helpers import grant_operation
    from modules.hr import services
    from modules.hr.models import PersonInformationChange

    person, actor = execution["person"], execution["user"]
    grant_operation(person, "hr.view_people", "all")
    grant_operation(person, "hr.review_onboarding_materials", "all")
    current = _personal_info(
        execution,
        ["联系方式"],
        phone="13000000002",
        address="合成地址",
        school="未选择的字段不能写入",
    )
    assert run(current).state == "APPLIED", current.error_code
    current.next_attempt_at = timezone.now() - timedelta(seconds=1)
    current.save(update_fields=["next_attempt_at"])
    assert run(current).state == "APPLIED", current.error_code

    older = _personal_info(
        execution,
        ["联系电话", "毕业院校"],
        instance="older-info",
        end=timezone.now() - timedelta(minutes=3),
        phone="13000000001",
        school="合成学校",
    )
    assert run(older).state == "APPLIED", older.error_code
    dossier = services.person_detail(actor, person.pk)["dossier"]
    assert dossier["values"]["phone"] == "13000000002"
    assert dossier["values"]["address"] == "合成地址"
    assert dossier["values"]["school"] == "合成学校"
    assert PersonInformationChange.objects.filter(person=person).count() == 2
    assert execution["identity"].employee_no == person.employee_no

    execution["remote"]["detail"] = replace(
        execution["remote"]["detail"], status="CANCELED", end_time=None
    )
    next_poll = older.next_attempt_at
    monkeypatch.setattr(timezone, "now", lambda: next_poll)
    assert run(older).state == "REVIEW_REQUIRED"
    dossier = services.person_detail(actor, person.pk)["dossier"]
    assert dossier["approved_info_review_required"]
    assert dossier["values"]["phone"] == "13000000002"


def test_personal_information_rejects_before_cutover_and_ambiguous_identity(execution):
    from modules.hr.models import PersonInformationChange

    job = _personal_info(execution, ["联系地址"], address="合成地址")
    policy = execution["policy"]
    policy.personal_info_started_at = timezone.now() - timedelta(minutes=2)
    policy.save(update_fields=["personal_info_started_at"])
    assert run(job).state == "BEFORE_CUTOFF"
    invalid = _personal_info(execution, ["联系电话"], instance="wrong-person", phone="13000000001")
    execution["remote"]["contact"]["employee_no"] = "OTHER-MCE"
    assert run(invalid).state == "REVIEW_REQUIRED"
    assert invalid.error_code == "approval_identity_conflict"
    assert not PersonInformationChange.objects.exists()


def test_personal_information_bank_source_keeps_versions_and_distinct_accounts(execution, settings):
    from cryptography.fernet import Fernet

    from granular_helpers import grant_operation
    from modules.audit.models import BusinessOperation
    from modules.hr import services
    from modules.hr.models import PersonBankAccount, PersonBankAccountSource
    from modules.integration.models import PersonnelAttachmentArchive

    settings.HR_BANK_ACCOUNT_ENCRYPTION_KEYS = {"synthetic": Fernet.generate_key().decode()}
    settings.HR_BANK_ACCOUNT_ACTIVE_KEY = "synthetic"
    settings.HR_BANK_ACCOUNT_LOOKUP_KEY = "synthetic-only-" * 4
    person = execution["person"]
    grant_operation(person, "hr.view_people", "all")
    grant_operation(person, "hr.view_person_bank_summary", "all")
    details = grant_operation(person, "hr.view_person_bank_details", "all")
    grant_operation(person, "hr.view_person_material_attachments", "all")
    first_card = "1020000000000001"
    second_card = "2020000000000001"
    for seq, number, branch in [
        (1, first_card, "旧开户支行"),
        (2, first_card, "更正开户支行"),
        (3, second_card, "第二个账户支行"),
    ]:
        job = _personal_info(
            execution,
            ["银行卡"],
            instance=f"bank-{seq}",
            bank_account=number,
            bank_branch=branch,
            bank_name="中国银行",
            bank_card_pdf=[f"https://media.feishu.cn/download/test-doc-{seq}.pdf?secret=test"],
        )
        assert run(job).state == "APPLIED", job.error_code
    assert PersonBankAccount.objects.filter(person=person).count() == 2
    assert PersonBankAccountSource.objects.count() == 3
    assert PersonnelAttachmentArchive.objects.filter(person=person).count() == 3
    accounts = services.person_bank_accounts(execution["user"], person.pk)
    assert len(accounts) == 2
    assert accounts[0]["state"] == "NEEDS_REVIEW"
    assert len(accounts[0]["source_details"]) == 2
    assert all(row["has_attachment"] for row in accounts[0]["source_details"])
    assert first_card not in repr(accounts)
    assert "secret=test" not in repr(accounts)
    details.delete()
    summaries = services.person_bank_accounts(execution["user"], person.pk)
    assert len(summaries) == 2 and len(summaries[0]["source_details"]) == 2
    assert all(
        not source["has_attachment"] and source["attachments"] == []
        for row in summaries
        for source in row["source_details"]
    )
    changes = BusinessOperation.objects.filter(action="person_information.applied")
    assert changes.count() == 3
    assert first_card not in repr(list(changes.values("before", "after")))
