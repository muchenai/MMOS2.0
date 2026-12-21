"""Real durable state transitions and controlled file access; only network/storage are faked."""

from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from django.core.exceptions import PermissionDenied
from django.core.files.storage import default_storage
from django.utils import timezone
from ninja.errors import HttpError
from tests import test_granular_project_operations as granular
from tests.test_project_incentive_source import instance_body

from granular_helpers import grant_operation
from modules.annotation.models import ProjectIncentivePlan
from modules.integration import services
from modules.integration.feishu.project_incentive_client import (
    DEFINITION,
    ProjectIncentiveError,
    normalize_instance,
)
from modules.integration.models import (
    ProjectIncentiveAttachment,
    ProjectIncentiveBackfill,
    ProjectIncentiveJob,
    ProjectIncentiveReceipt,
    ProjectIncentiveSource,
)
from modules.integration.use_cases import project_incentive_jobs as runtime
from modules.organization.models import Organization

pytestmark = pytest.mark.django_db(transaction=True)
ctx = granular.ctx


@pytest.fixture
def source(ctx, settings, tmp_path, monkeypatch):
    settings.LEGACY_MEDIA_ROOT = tmp_path
    settings.FEISHU_PROJECT_APP_ID = "project-app"
    settings.FEISHU_PROJECT_APP_SECRET = "synthetic-secret"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["test-tenant"]
    settings.PROJECT_INCENTIVE_SYNC_ENABLED = True
    settings.PROJECT_INCENTIVE_LIVE_VERIFIED = True
    settings.STORAGES = {
        "default": {
            "BACKEND": "django.core.files.storage.FileSystemStorage",
            "OPTIONS": {"location": str(tmp_path)},
        }
    }
    monkeypatch.setattr(runtime, "_enqueue", lambda job_id: None)
    return ProjectIncentiveSource.objects.create(
        company=Organization.objects.get(organization_type="COMPANY"),
        app_id="project-app",
        tenant_key="test-tenant",
        approval_code=DEFINITION,
        enabled=True,
        activated_at=timezone.now() - timedelta(days=2),
    )


@pytest.fixture
def job(source):
    return ProjectIncentiveJob.objects.create(
        source=source, generation=source.generation, instance_code="instance-one"
    )


def fake_reader(monkeypatch, *, status="APPROVED", on_fetch=None, download=None):
    class Reader:
        def __init__(self, source):
            self.count = 0

        def verify_definition(self):
            return None

        def fetch_instance(self, code):
            self.count += 1
            if on_fetch:
                on_fetch(self.count)
            return normalize_instance(instance_body(status=status), code)

        def list_instances(self, start, end, page_token=""):
            assert end - start <= timedelta(hours=10)
            return ["instance-one"], "", False

    monkeypatch.setattr(runtime, "FeishuProjectIncentiveClient", Reader)
    monkeypatch.setattr(runtime, "download_attachment", download or (lambda url: b"synthetic file"))
    return Reader


def test_approved_job_publishes_two_groups_once_and_cached_file_id_survives_recheck(
    source, job, monkeypatch
):
    fake_reader(monkeypatch)
    runtime.process_job(job.pk)
    job.refresh_from_db()
    assert job.state == "SUCCEEDED" and job.source_status == "APPROVED"
    plan = ProjectIncentivePlan.objects.get()
    files = list(ProjectIncentiveAttachment.objects.filter(current=True))
    assert {file.group for file in files} == {"rules", "financial"}
    assert all(default_storage.exists(file.storage_key) for file in files)
    ids = {file.pk for file in files}
    job.state, job.attempt_count = "PENDING", 0
    job.next_attempt_at = timezone.now()
    job.save()
    runtime.process_job(job.pk)
    assert (
        set(ProjectIncentiveAttachment.objects.filter(current=True).values_list("pk", flat=True))
        == ids
    )
    plan.refresh_from_db()
    assert plan.version == 1


@pytest.mark.parametrize("missing", [True, False])
def test_recheck_restores_missing_attachment_but_never_overwrites_other_bytes(
    source, job, monkeypatch, missing
):
    fake_reader(monkeypatch)
    runtime.process_job(job.pk)
    file = ProjectIncentiveAttachment.objects.get(group="rules")
    if missing:
        default_storage.delete(file.storage_key)
    else:
        with default_storage.open(file.storage_key, "wb") as stream:
            stream.write(b"different bytes")
    job.refresh_from_db()
    job.next_attempt_at = timezone.now() - timedelta(seconds=1)
    job.save()
    monkeypatch.setattr(runtime, "poll_source", lambda pk: None)
    assert runtime.recover_jobs()["queued"] == 1
    runtime.process_job(job.pk)
    job.refresh_from_db()
    file.refresh_from_db()
    assert file.current
    with default_storage.open(file.storage_key, "rb") as stream:
        if missing:
            assert (job.state, file.status) == ("SUCCEEDED", "READY")
            assert stream.read() == b"synthetic file"
        else:
            assert (job.state, file.status) == ("FAILED", "FAILED")
            assert stream.read() == b"different bytes"


def test_same_slot_changed_content_archives_old_bytes_and_never_reuses_wrong_cache(
    source, job, monkeypatch
):
    fake_reader(monkeypatch, download=lambda url: b"old bytes")
    runtime.process_job(job.pk)
    old_keys = list(ProjectIncentiveAttachment.objects.values_list("storage_key", flat=True))
    job.refresh_from_db()
    job.state, job.attempt_count, job.next_attempt_at = "PENDING", 0, timezone.now()
    job.save()
    fake_reader(monkeypatch, download=lambda url: b"new bytes")
    runtime.process_job(job.pk)
    current = list(ProjectIncentiveAttachment.objects.filter(current=True))
    assert len(current) == 2
    assert all(file.storage_key not in old_keys for file in current)
    assert ProjectIncentiveAttachment.objects.filter(current=False).count() == 2
    assert ProjectIncentivePlan.objects.get().version == 2


def test_pending_created_long_ago_is_retained_and_rechecked_after_cursor_moves(
    source, job, monkeypatch
):
    fake_reader(monkeypatch, status="PENDING")
    runtime.process_job(job.pk)
    assert not ProjectIncentivePlan.objects.exists()
    job.refresh_from_db()
    job.next_attempt_at = timezone.now() - timedelta(seconds=1)
    job.save()
    source.poll_cursor = timezone.now()
    source.save()
    monkeypatch.setattr(runtime, "poll_source", lambda pk: None)
    assert runtime.recover_jobs()["queued"] == 1
    fake_reader(monkeypatch)
    runtime.process_job(job.pk)
    assert ProjectIncentivePlan.objects.count() == 1


def test_generation_change_during_external_read_retains_private_reservations(
    source, job, monkeypatch
):
    def change(count):
        if count == 2:
            ProjectIncentiveSource.objects.filter(pk=source.pk).update(generation=2)

    fake_reader(monkeypatch, on_fetch=change)
    runtime.process_job(job.pk)
    assert not ProjectIncentivePlan.objects.exists()
    rows = list(ProjectIncentiveAttachment.objects.all())
    assert len(rows) == 2
    assert all(not row.current and row.status == "STAGED" for row in rows)
    assert all(default_storage.exists(row.storage_key) for row in rows)


def test_partial_download_persists_success_and_retries_only_bounded_attempts(
    source, job, monkeypatch
):
    def download(url):
        if "financial" in url:
            raise ProjectIncentiveError("attachment_unavailable", retryable=True)
        return b"rules bytes"

    fake_reader(monkeypatch, download=download)
    for _attempt in range(4):
        ProjectIncentiveJob.objects.filter(pk=job.pk).update(next_attempt_at=timezone.now())
        runtime.process_job(job.pk)
    job.refresh_from_db()
    assert job.state == "FAILED" and job.attempt_count == 4
    assert ProjectIncentiveAttachment.objects.filter(current=True, status="READY").count() == 1
    assert ProjectIncentiveAttachment.objects.filter(current=True, status="FAILED").count() == 1
    assert (
        services.project_incentive_sync_summary(source.pk, job.instance_code)["sync_status"]
        == "PARTIAL"
    )


def test_lease_recovery_exhausts_after_four_attempts(source, job, monkeypatch):
    job.state, job.attempt_count = "PROCESSING", 4
    job.lease_until = timezone.now() - timedelta(seconds=1)
    job.save()
    monkeypatch.setattr(runtime, "poll_source", lambda pk: None)
    runtime.recover_jobs()
    job.refresh_from_db()
    assert job.state == "FAILED" and job.error_code == "worker_lease_expired"


def test_event_duplicate_old_order_and_conflicting_uuid_do_not_requeue(source, monkeypatch):
    from modules.integration.feishu import project_incentive_websocket as channel

    event = SimpleNamespace(
        app_id=source.app_id,
        tenant_key=source.tenant_key,
        approval_code=DEFINITION,
        event_id="event1",
        payload_hash="a" * 64,
        instance_code="instance-one",
        operation_time=int(timezone.now().timestamp() * 1000),
    )
    monkeypatch.setattr(channel, "parse_trusted_event", lambda body: event)
    first = runtime.observe_event(b"synthetic")
    same = runtime.observe_event(b"synthetic")
    assert first.pk == same.pk and ProjectIncentiveJob.objects.count() == 1
    event.payload_hash = "b" * 64
    with pytest.raises(ProjectIncentiveError, match="event_conflict"):
        runtime.observe_event(b"synthetic")
    assert ProjectIncentiveReceipt.objects.count() == 1
    job = ProjectIncentiveJob.objects.get()
    job.state = "SUCCEEDED"
    job.save()
    event.event_id, event.operation_time = "event2", event.operation_time - 1000
    runtime.observe_event(b"older")
    job.refresh_from_db()
    assert job.state == "SUCCEEDED"


def test_raw_bytes_cannot_enter_trusted_sdk_channel():
    from modules.integration.feishu.event_verifier import VerificationError
    from modules.integration.feishu.project_incentive_websocket import parse_trusted_event

    with pytest.raises(VerificationError, match="project_incentive_channel_required"):
        parse_trusted_event(b"{}")


def test_sensitive_metadata_hidden_and_download_rechecks_revoked_scope(
    ctx, source, job, monkeypatch
):
    fake_reader(monkeypatch)
    runtime.process_job(job.pk)
    for code in ("annotation.view_project", "annotation.view_project_incentive_plans"):
        grant_operation(ctx.person, code)
    plan = ProjectIncentivePlan.objects.get()
    rows = services.project_incentive_attachment_metadata(ctx.actor, plan.pk)
    assert [row["group"] for row in rows] == ["rules"]
    financial = ProjectIncentiveAttachment.objects.get(group="financial", current=True)
    with pytest.raises(PermissionDenied):
        services.project_incentive_attachment_download(ctx.actor, plan.pk, financial.pk)
    grant_operation(ctx.person, "annotation.view_project_incentive_sensitive_attachments")
    response = services.project_incentive_attachment_download(ctx.actor, plan.pk, financial.pk)
    assert response["Cache-Control"] == "private, no-store"
    # This is a direct service test inside pytest's transaction, not a request lifecycle.
    response.file_to_stream.close()
    grant_operation(
        ctx.person, "annotation.view_project_incentive_sensitive_attachments", effect="deny"
    )
    with pytest.raises(PermissionDenied):
        services.project_incentive_attachment_download(ctx.actor, plan.pk, financial.pk)


def test_backfill_is_preview_only_until_explicit_current_confirmation(ctx, source, monkeypatch):
    from modules.integration.use_cases import project_incentive_backfill as history

    grant_operation(ctx.person, "integration.manage_project_incentive_sync")
    monkeypatch.setattr(history, "_send", lambda pk: None)
    monkeypatch.setattr(
        history, "FeishuProjectIncentiveClient", fake_reader(monkeypatch, status="PENDING")
    )
    start, end = timezone.now() - timedelta(days=3), timezone.now() - timedelta(days=2)
    result = history.create_preview(ctx.actor, source.pk, start, end)
    assert not ProjectIncentiveJob.objects.exists()
    for _ in range(3):
        history.process_preview(result["id"])
    row = ProjectIncentiveBackfill.objects.get(pk=result["id"])
    assert row.state == "READY" and row.instance_codes == ["instance-one"]
    assert not ProjectIncentiveJob.objects.exists()
    request_id = uuid4()
    confirmed = history.confirm(ctx.actor, row.pk, request_id)
    assert confirmed["state"] == "CONFIRMED" and ProjectIncentiveJob.objects.count() == 1
    history.confirm(ctx.actor, row.pk, request_id)
    assert ProjectIncentiveJob.objects.count() == 1


def test_confirmed_backfill_rechecks_a_published_approval_once(ctx, source, job, monkeypatch):
    from modules.integration.use_cases import project_incentive_backfill as history

    fake_reader(monkeypatch)
    runtime.process_job(job.pk)
    assert ProjectIncentivePlan.objects.get().is_current
    grant_operation(ctx.person, "integration.manage_project_incentive_sync")
    reader = fake_reader(monkeypatch, status="CANCELED")
    monkeypatch.setattr(history, "FeishuProjectIncentiveClient", reader)
    monkeypatch.setattr(history, "_send", lambda pk: None)
    queued = []
    monkeypatch.setattr(history, "_enqueue", queued.append)
    start = timezone.now() - timedelta(days=3)
    pk = history.create_preview(ctx.actor, source.pk, start, start + timedelta(hours=6))["id"]
    history.process_preview(pk)
    request_id = uuid4()
    history.confirm(ctx.actor, pk, request_id)
    history.confirm(ctx.actor, pk, request_id)
    assert queued == [job.pk]
    runtime.process_job(job.pk)
    job.refresh_from_db()
    assert (job.state, job.source_status) == ("SUCCEEDED", "CANCELED")
    assert not ProjectIncentivePlan.objects.get().is_current
    assert not ProjectIncentiveAttachment.objects.filter(current=True).exists()


def test_backfill_generation_change_requires_new_preview(ctx, source, monkeypatch):
    from modules.integration.use_cases import project_incentive_backfill as history

    grant_operation(ctx.person, "integration.manage_project_incentive_sync")
    row = ProjectIncentiveBackfill.objects.create(
        source=source,
        generation=1,
        requested_by=ctx.actor,
        start_at=timezone.now() - timedelta(days=2),
        end_at=timezone.now() - timedelta(days=1),
        cursor=timezone.now() - timedelta(days=1),
        expires_at=timezone.now() + timedelta(hours=1),
        state="READY",
        instance_codes=["instance-one"],
    )
    source.generation += 1
    source.save()
    with pytest.raises(HttpError) as error:
        history.confirm(ctx.actor, row.pk, uuid4())
    assert error.value.status_code == 409 and not ProjectIncentiveJob.objects.exists()


@pytest.mark.parametrize("mode", ["LEGACY", "GRANULAR"])
def test_configuration_current_grants_and_explicit_deny(ctx, source, mode):
    from django.contrib.auth.models import Permission

    from modules.iam.models import BusinessPermissionCutover
    from modules.integration.use_cases.project_incentive_configuration import require_actor

    BusinessPermissionCutover.objects.filter(pk=1).update(mode=mode)
    permission = Permission.objects.get(codename="manage_project_incentive_sync")
    ctx.actor.user_permissions.add(permission)
    grant_operation(ctx.person, "integration.manage_project_incentive_sync", effect="deny")
    with pytest.raises(PermissionDenied):
        require_actor(ctx.actor)


def test_legacy_configuration_manual_scope_allows_without_django_user_grant(ctx, source):
    from modules.iam.models import BusinessPermissionCutover
    from modules.integration.use_cases.project_incentive_configuration import require_actor

    BusinessPermissionCutover.objects.filter(pk=1).update(mode="LEGACY")
    grant_operation(ctx.person, "integration.manage_project_incentive_sync")
    assert require_actor(ctx.actor).pk == ctx.actor.pk


def test_file_open_rechecks_authorization_and_closes_on_revocation(ctx, source, job, monkeypatch):
    fake_reader(monkeypatch)
    runtime.process_job(job.pk)
    for code in ("annotation.view_project", "annotation.view_project_incentive_plans"):
        grant_operation(ctx.person, code)
    plan = ProjectIncentivePlan.objects.get()
    file = ProjectIncentiveAttachment.objects.get(group="rules", current=True)
    opened = []
    from modules.integration.use_cases import project_incentive_files

    storage = project_incentive_files.get_file_storage(file)
    original_open = storage.open

    def slow_open(*args, **kwargs):
        stream = original_open(*args, **kwargs)
        opened.append(stream)
        grant_operation(ctx.person, "annotation.view_project_incentive_plans", effect="deny")
        return stream

    monkeypatch.setattr(storage, "open", slow_open)
    monkeypatch.setattr(project_incentive_files, "get_file_storage", lambda row: storage)
    with pytest.raises(PermissionDenied):
        services.project_incentive_attachment_download(ctx.actor, plan.pk, file.pk)
    assert opened[0].closed


def test_lease_heartbeat_allows_large_bounded_batch_without_reviving_expired_work(
    source, job, monkeypatch
):
    now = timezone.now()
    clock = [now]
    monkeypatch.setattr(runtime.timezone, "now", lambda: clock[0])

    def slow_file(url):
        clock[0] += timedelta(minutes=4)
        return b"synthetic file"

    fake_reader(monkeypatch, download=slow_file)
    runtime.process_job(job.pk)
    job.refresh_from_db()
    assert job.state == "SUCCEEDED"
    job.state, job.worker_token = "PROCESSING", uuid4()
    job.lease_until = clock[0] - timedelta(seconds=1)
    job.save()
    with pytest.raises(ProjectIncentiveError, match="work_stale"):
        runtime._renew_lease(source, job)


def test_final_reverted_read_during_file_validation_disables_existing_plan(
    source, job, monkeypatch
):
    fake_reader(monkeypatch)
    runtime.process_job(job.pk)
    job.refresh_from_db()
    job.state, job.attempt_count, job.next_attempt_at = "PENDING", 0, timezone.now()
    job.save()

    class RevertedReader:
        def __init__(self, source):
            self.count = 0

        def verify_definition(self):
            pass

        def fetch_instance(self, code):
            self.count += 1
            return normalize_instance(instance_body(reverted=self.count >= 3), code)

    monkeypatch.setattr(runtime, "FeishuProjectIncentiveClient", RevertedReader)
    runtime.process_job(job.pk)
    plan = ProjectIncentivePlan.objects.get()
    assert plan.source_status == "REVERTED" and not plan.is_current
    assert not ProjectIncentiveAttachment.objects.filter(current=True).exists()


def test_incentive_sources_and_jobs_expose_company_display_fields(ctx, source, job, monkeypatch):
    from modules.integration.models import FeishuTenant

    FeishuTenant.objects.update_or_create(
        tenant_key=source.tenant_key, defaults={"name": "测试飞书企业", "status": "ACTIVE"}
    )
    fake_reader(monkeypatch)
    runtime.process_job(job.pk)

    grant_operation(ctx.person, "integration.manage_project_incentive_sync")
    options = services.project_incentive_source_options(ctx.actor)
    assert options["tenants"] == [{"tenant_key": source.tenant_key, "name": "测试飞书企业"}]

    source_rows = services.project_incentive_sources(ctx.actor)
    assert len(source_rows) == 1
    assert source_rows[0]["company_name"] == source.company.organization_name
    assert source_rows[0]["tenant_key"] == source.tenant_key
    assert source_rows[0]["tenant_name"] == "测试飞书企业"

    # Without domain view permission, job rows must not leak confidential project names.
    job_page = services.project_incentive_jobs(ctx.actor)
    assert job_page["total"] == 1
    assert job_page["items"][0]["source_company_name"] == source.company.organization_name
    assert job_page["items"][0]["source_tenant_name"] == "测试飞书企业"
    assert job_page["items"][0]["source_project_name"] == ""
    assert job_page["items"][0]["serial_number"] == ""

    # Succeeded job is excluded when filtering only_incomplete=True.
    assert services.project_incentive_jobs(ctx.actor, only_incomplete=True)["total"] == 0

    # Once authorized to view the project's incentive plans, readable labels are populated.
    grant_operation(ctx.person, "annotation.view_project", "all")
    grant_operation(ctx.person, "annotation.view_project_incentive_plans", "all")
    authorized_jobs = services.project_incentive_jobs(ctx.actor)
    assert authorized_jobs["items"][0]["serial_number"] == "SN-1"
    assert authorized_jobs["items"][0]["source_project_name"] == "项目"
