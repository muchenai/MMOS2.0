from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from modules.integration import services
from modules.integration.feishu.approval_client import (
    ApprovalDisplayDetail,
    ApprovalInstanceDetail,
    ApprovalInstancePage,
    ApprovalReadError,
)
from modules.integration.feishu.attendance_forms import LEAVE_CODE, OVERTIME_CODE
from modules.integration.models import (
    ApprovalDisplayMetadata,
    AttendanceApprovalHistory,
    AttendanceApprovalRead,
    FeishuSyncConfig,
    FeishuTenant,
)
from modules.integration.use_cases import attendance_approval_reads as reads
from modules.integration.use_cases.approval_display_sync import _record
from modules.organization.models import Organization

pytestmark = pytest.mark.django_db


@pytest.fixture
def source(settings, monkeypatch):
    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    settings.FEISHU_HR_APP_ID = "attendance-app"
    settings.FEISHU_HR_APP_SECRET = "synthetic"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["attendance-tenant"]
    company = Organization.objects.create(
        organization_code="attendance-company",
        organization_name="公司",
        organization_type="COMPANY",
    )
    tenant = FeishuTenant.objects.create(tenant_key="attendance-tenant")
    config = FeishuSyncConfig.objects.create(
        app_id="attendance-app", tenant=tenant, company=company, read_enabled=True
    )
    monkeypatch.setattr(reads, "_enqueue_read", lambda pk, **kwargs: None)
    monkeypatch.setattr(reads, "_enqueue_history", lambda pk, **kwargs: None)
    detail = ApprovalInstanceDetail(
        instance_code="instance-one",
        approval_code=LEAVE_CODE,
        status="APPROVED",
        reverted=False,
        initiator_open_id="ou_person",
        controls=(),
        start_time=datetime(2026, 10, 1, tzinfo=UTC),
    )
    return SimpleNamespace(config=config, detail=detail)


def test_event_reader_uses_current_state_and_keeps_last_success_on_failure(source, monkeypatch):
    f = source
    payload = ApprovalDisplayDetail(
        instance=f.detail,
        serial_number="serial",
        form_fields={
            "leave_type": "事假",
            "start_at": "2026-11-30T09:00:00+08:00",
            "end_at": "2026-12-02T18:00:00+08:00",
        },
    )

    class Reader:
        def __init__(self, **kwargs):
            pass

        def fetch_display_metadata(self, *args):
            return payload

    monkeypatch.setattr(reads, "FeishuApprovalClient", Reader)
    first, _ = _record(f.config, f.detail)
    services.request_attendance_event_read(first.pk)
    request = AttendanceApprovalRead.objects.get()
    services.read_attendance_approval(request.pk)
    request.refresh_from_db()
    assert request.state == "succeeded" and request.last_success_fields["leave_type"] == "事假"
    assert ApprovalDisplayMetadata.objects.get().outing_fields["feishu_status"] == "APPROVED"
    reads.request_attendance_read(f.config, "instance-one", LEAVE_CODE, "retry-source")

    def unavailable(*args):
        raise ApprovalReadError("approval_read_unavailable")

    monkeypatch.setattr(Reader, "fetch_display_metadata", unavailable)
    services.read_attendance_approval(request.pk)
    request.refresh_from_db()
    assert request.error_code == "approval_read_unavailable"
    assert request.last_success_fields["leave_type"] == "事假"
    assert ApprovalDisplayMetadata.objects.get().outing_fields["leave_type"] == "事假"


def test_late_approved_event_is_reread_as_revoked(source, monkeypatch):
    f = source
    revoked = replace(f.detail, status="REVERTED", reverted=True)
    _record(f.config, revoked)
    late, _ = _record(f.config, f.detail)
    assert late.approval_status == "APPROVED"
    payload = ApprovalDisplayDetail(
        instance=revoked,
        serial_number="serial",
        form_fields={
            "start_at": "2026-11-30T09:00:00+08:00",
            "end_at": "2026-12-02T18:00:00+08:00",
        },
    )
    monkeypatch.setattr(
        reads,
        "FeishuApprovalClient",
        lambda **kwargs: SimpleNamespace(fetch_display_metadata=lambda *args: payload),
    )
    services.request_attendance_event_read(late.pk)
    services.read_attendance_approval(AttendanceApprovalRead.objects.get().pk)
    projection = ApprovalDisplayMetadata.objects.get()
    assert projection.outing_fields["feishu_status"] == "REVERTED"
    assert projection.source_event.approval_status == "REVERTED"
    assert projection.source_event.event_version > late.event_version


def test_failed_event_does_not_block_later_reads_or_a_new_event(source, monkeypatch):
    first, _ = _record(source.config, source.detail)
    pk = services.request_attendance_event_read(first.pk)
    AttendanceApprovalRead.objects.filter(pk=pk).update(
        state="failed", attempt_count=4, error_code="approval_read_unavailable"
    )
    queued = []
    monkeypatch.setattr(reads, "_enqueue_read", lambda pk, **kwargs: queued.append(pk))
    services.request_attendance_event_read(first.pk)
    assert services.queue_approval_display_reads(limit=1) == 0
    assert queued == []

    _record(source.config, replace(source.detail, instance_code="later"))
    for _ in range(2):
        assert services.queue_approval_display_reads(limit=1) == 1
    later = AttendanceApprovalRead.objects.get(instance_code="later")
    assert queued == [later.pk, later.pk]

    newer, _ = _record(source.config, replace(source.detail, status="REVERTED", reverted=True))
    assert services.queue_approval_display_reads(limit=2) == 2
    task = AttendanceApprovalRead.objects.get(pk=pk)
    assert task.request_key == f"event:{newer.pk}"
    assert task.state == "pending" and task.attempt_count == 0 and not task.error_code
    assert queued.count(pk) == 1


def test_config_version_change_allows_retry_of_failed_event(source, monkeypatch):
    event, _ = _record(source.config, source.detail)
    pk = services.request_attendance_event_read(event.pk)
    AttendanceApprovalRead.objects.filter(pk=pk).update(state="failed", attempt_count=4)
    source.config.version += 1
    source.config.save(update_fields=["version"])
    queued = []
    monkeypatch.setattr(reads, "_enqueue_read", lambda pk, **kwargs: queued.append(pk))
    assert services.queue_approval_display_reads(limit=1) == 1
    assert queued == [pk]
    task = AttendanceApprovalRead.objects.get(pk=pk)
    assert task.config_version == source.config.version
    assert task.state == "pending" and task.attempt_count == 0


def test_history_scan_resumes_across_pages_and_more_than_seven_days(source, monkeypatch):
    start = datetime(2026, 9, 1, tzinfo=UTC)
    end = start + timedelta(days=8)
    ids = services.request_attendance_approval_history(
        start_at=start, through_at=end, request_key="historical-all-states"
    )
    assert len(ids) == 2
    assert (
        services.request_attendance_approval_history(
            start_at=start, through_at=end, request_key="historical-all-states"
        )
        == ids
    )
    calls = []

    class Reader:
        def __init__(self, **kwargs):
            pass

        def list_instances(self, code, **kwargs):
            calls.append((code, kwargs))
            if kwargs["start_time"] == start and not kwargs["page_token"]:
                return ApprovalInstancePage(("instance-one",), True, "next")
            return ApprovalInstancePage(("instance-two",), False, None)

    monkeypatch.setattr(reads, "FeishuApprovalClient", Reader)
    job = AttendanceApprovalHistory.objects.get(pk=ids[0])
    while job.state != "succeeded":
        services.read_attendance_approval_history(job.pk)
        job.refresh_from_db()
    assert job.cursor_at == end
    assert len(calls) == 3
    assert calls[1][1]["page_token"] == "next"
    assert all(call[1]["end_time"] - call[1]["start_time"] <= timedelta(days=7) for call in calls)
    assert {row.approval_code for row in AttendanceApprovalRead.objects.all()} == {LEAVE_CODE}
    assert AttendanceApprovalRead.objects.count() == 2
    assert job.discovered_count == job.items.count() == 2
    assert reads.approval_history_progress(LEAVE_CODE)["pending_count"] == 2
    assert not any("status" in args for _, args in calls)


@pytest.mark.parametrize("failures", [1, 4])
def test_history_retry_budget_belongs_to_current_page(source, monkeypatch, failures):
    start = source.detail.start_time
    (pk,) = services.request_attendance_approval_history(
        start_at=start,
        through_at=start + timedelta(days=1),
        request_key="page-retry",
        approval_codes=[LEAVE_CODE],
    )
    job = AttendanceApprovalHistory.objects.get(pk=pk)
    job.attempt_count = 3
    job.save(update_fields=["attempt_count"])
    tokens = []

    def read_page(code, *, page_token, **kwargs):
        tokens.append(page_token)
        if page_token is None:
            return ApprovalInstancePage(("one",), True, "next")
        if len(tokens) <= failures + 1:
            raise ApprovalReadError("approval_read_unavailable", retryable=True)
        return ApprovalInstancePage(("one", "two"), False, None)

    monkeypatch.setattr(
        reads, "FeishuApprovalClient", lambda **kwargs: SimpleNamespace(list_instances=read_page)
    )
    now = reads.timezone.now()
    monkeypatch.setattr(reads.timezone, "now", lambda: now)
    for attempt in range(1, failures + 1):
        services.read_attendance_approval_history(pk)
        job.refresh_from_db()
        assert job.state == ("failed" if attempt == 4 else "pending")
        assert job.attempt_count == attempt and job.page_token == "next"
        assert job.discovered_count == job.items.count() == 1
        if attempt < 4:
            assert job.next_attempt_at == now + timedelta(seconds=30 * 2 ** (attempt - 1))
            now = job.next_attempt_at

    services.read_attendance_approval_history(pk)
    job.refresh_from_db()
    if failures == 4:
        assert job.state == "failed" and tokens == [None] + ["next"] * 4
    else:
        assert job.state == "succeeded" and job.attempt_count == 0
        assert job.discovered_count == job.items.count() == 2
        assert tokens == [None, "next", "next"]


def test_history_survives_live_event_failure_retry_and_later_refresh(source, monkeypatch):
    start = source.detail.start_time

    class Reader:
        def list_instances(self, code, **kwargs):
            return ApprovalInstancePage((source.detail.instance_code,), False, None)

        def fetch_display_metadata(self, *args):
            raise ApprovalReadError("approval_read_unavailable")

    reader = Reader()
    monkeypatch.setattr(reads, "FeishuApprovalClient", lambda **kwargs: reader)
    (backfill,) = services.request_attendance_approval_history(
        start_at=start,
        through_at=start + timedelta(days=1),
        request_key="ui:backfill",
        approval_codes=[LEAVE_CODE],
    )
    services.read_attendance_approval_history(backfill)
    event, _ = _record(source.config, source.detail)
    pk = services.request_attendance_event_read(event.pk)
    progress = reads.approval_history_progress(LEAVE_CODE)
    assert progress["state"] == "READING"
    assert progress["discovered_count"] == progress["pending_count"] == 1
    assert progress["completed_count"] == progress["failed_count"] == 0

    AttendanceApprovalRead.objects.filter(pk=pk).update(attempt_count=3)
    services.read_attendance_approval(pk)
    failed = reads.approval_history_progress(LEAVE_CODE)
    assert failed["state"] == "FAILED" and failed["failed_count"] == 1
    assert failed["pending_count"] == failed["completed_count"] == 0

    reads.request_attendance_read(source.config, source.detail.instance_code, LEAVE_CODE, "retry")
    assert reads.approval_history_progress(LEAVE_CODE) == progress
    payload = ApprovalDisplayDetail(instance=source.detail, serial_number="recovered")
    monkeypatch.setattr(reader, "fetch_display_metadata", lambda *args: payload)
    monkeypatch.setattr(
        "modules.integration.feishu.approval_contact_client.FeishuApprovalContactClient"
        ".fetch_contact_reference",
        lambda *args, **kwargs: {},
    )
    services.read_attendance_approval(pk)
    done = reads.approval_history_progress(LEAVE_CODE)
    assert done["state"] == "COMPLETED" and done["completed_count"] == 1
    assert done["failed_count"] == done["pending_count"] == 0
    reads.request_attendance_read(source.config, source.detail.instance_code, LEAVE_CODE, "later")
    assert reads.approval_history_progress(LEAVE_CODE) == done


def test_overlapping_sync_keeps_backfill_membership_and_priority(source, monkeypatch):
    start = source.detail.start_time
    page = ApprovalInstancePage((source.detail.instance_code,), False, None)
    reader = SimpleNamespace(list_instances=lambda *args, **kwargs: page)
    monkeypatch.setattr(reads, "FeishuApprovalClient", lambda **kwargs: reader)
    for key, days in [("ui:backfill", 7), ("sync:refresh", 1)]:
        (job_id,) = services.request_attendance_approval_history(
            start_at=start,
            through_at=start + timedelta(days=days),
            request_key=key,
            approval_codes=[LEAVE_CODE],
        )
        services.read_attendance_approval_history(job_id)
    read = AttendanceApprovalRead.objects.get()
    assert AttendanceApprovalHistory.objects.filter(items__read=read).count() == 2
    progress = reads.approval_history_progress(LEAVE_CODE)
    assert progress["state"] == "READING" and progress["pending_count"] == 1
    assert progress["through_date"] == (start + timedelta(days=7)).date()


def test_missing_legacy_membership_cannot_imply_completion(source):
    start = source.detail.start_time
    AttendanceApprovalHistory.objects.create(
        config=source.config,
        config_version=source.config.version,
        approval_code=LEAVE_CODE,
        request_key="legacy",
        start_at=start,
        through_at=start + timedelta(days=1),
        cursor_at=start + timedelta(days=1),
        state="succeeded",
        discovered_count=1,
    )
    progress = reads.approval_history_progress(LEAVE_CODE)
    assert progress["state"] == "FAILED"
    assert progress["discovered_count"] == progress["failed_count"] == 1
    assert progress["completed_count"] == progress["pending_count"] == 0


def test_history_page_conflict_rolls_back_membership_and_cursor(source, monkeypatch):
    start = source.detail.start_time
    reads.request_attendance_read(source.config, "conflict", OVERTIME_CODE, "event:existing")
    page = ApprovalInstancePage(("another", "conflict"), False, None)
    reader = SimpleNamespace(list_instances=lambda *args, **kwargs: page)
    monkeypatch.setattr(reads, "FeishuApprovalClient", lambda **kwargs: reader)
    (job_id,) = services.request_attendance_approval_history(
        start_at=start,
        through_at=start + timedelta(days=1),
        request_key="ui:conflict",
        approval_codes=[LEAVE_CODE],
    )
    services.read_attendance_approval_history(job_id)
    job = AttendanceApprovalHistory.objects.get(pk=job_id)
    assert job.error_code == "approval_read_identity_conflict" and job.state == "pending"
    assert job.cursor_at == start and job.discovered_count == 0
    assert not job.items.exists()
    assert AttendanceApprovalRead.objects.get().request_key == "event:existing"


def test_attendance_reads_and_display_ignore_non_hr_login_config(source, settings):
    from modules.integration.use_cases.approval_display_access import display_events
    from modules.integration.use_cases.approval_display_latest import latest_display_ids

    f = source
    settings.FEISHU_CLIENT_ID = "login-only-app"
    settings.FEISHU_CLIENT_SECRET = "synthetic-login-secret"
    login_config = FeishuSyncConfig.objects.create(
        app_id="login-only-app",
        tenant=f.config.tenant,
        company=f.config.company,
        read_enabled=True,
    )

    start = datetime(2026, 9, 1, tzinfo=UTC)
    end = start + timedelta(days=1)
    ids = services.request_attendance_approval_history(
        start_at=start, through_at=end, request_key="hr-only-history"
    )
    assert len(ids) == 2
    assert list(
        AttendanceApprovalHistory.objects.filter(pk__in=ids)
        .values_list("config_id", flat=True)
        .distinct()
    ) == [f.config.pk]

    hr_event, _ = _record(f.config, f.detail)
    login_event, _ = _record(login_config, f.detail)
    assert login_event.pk > hr_event.pk
    assert login_event.event_version == hr_event.event_version
    assert services.request_attendance_event_read(login_event.pk) is None
    assert list(display_events().values_list("pk", flat=True)) == [hr_event.pk]
    assert latest_display_ids() == [hr_event.pk]

    AttendanceApprovalHistory.objects.filter(pk__in=ids).update(state="succeeded")
    assert reads.attendance_history_state(LEAVE_CODE) == "COMPLETED"


def test_backfill_supports_all_ten_types_enforces_permission_and_tracks_progress(
    source, settings, monkeypatch
):
    from datetime import date

    from django.core.exceptions import PermissionDenied
    from tests.granular_helpers import (
        activate_granular_permissions,
        create_ready_actor,
        grant_operation,
    )

    from modules.integration.feishu.approval_field_mapping import DISPLAY_MAPPINGS
    from modules.integration.feishu.outing import OUTING_CODE
    from modules.integration.models import ApprovalExecutionJob

    activate_granular_permissions()
    viewer, viewer_person = create_ready_actor(settings, suffix="backfill-viewer")
    grant_operation(viewer_person, "integration.view_approval_events")
    grant_operation(viewer_person, "hr.view_people")

    admin, admin_person = create_ready_actor(settings, suffix="backfill-admin")
    grant_operation(admin_person, "integration.view_approval_events")
    grant_operation(admin_person, "hr.view_people")
    grant_operation(admin_person, "integration.configure_hr_approvals")
    actor_tenant, _ = FeishuTenant.objects.get_or_create(
        tenant_key=settings.FEISHU_ALLOWED_TENANT_KEYS[0]
    )
    source.config.tenant = actor_tenant
    source.config.save(update_fields=["tenant"])

    # Writable approval types require integration.configure_hr_approvals management permission.
    with pytest.raises(PermissionDenied):
        services.backfill_attendance_approval_history(
            viewer,
            start_date=date(2026, 11, 1),
            through_date=date(2026, 11, 15),
            approval_types=["RESIGNATION"],
        )

    # Admin can backfill writable types and outing approvals; only read-only records are created.
    res = services.backfill_attendance_approval_history(
        admin,
        start_date=date(2026, 11, 1),
        through_date=date(2026, 11, 15),
        approval_types=["RESIGNATION", "OUTING_REQUEST"],
    )
    assert res["queued_count"] == 2
    assert res["approval_types"] == ["RESIGNATION", "OUTING_REQUEST"]
    resignation_code = DISPLAY_MAPPINGS["RESIGNATION"].approval_code
    assert set(
        AttendanceApprovalHistory.objects.filter(pk__in=res["job_ids"]).values_list(
            "approval_code", flat=True
        )
    ) == {resignation_code, OUTING_CODE}

    resignation_detail = ApprovalInstanceDetail(
        instance_code="resign-hist-1",
        approval_code=resignation_code,
        status="APPROVED",
        reverted=False,
        initiator_open_id="ou_person",
        controls=(),
        start_time=datetime(2026, 11, 2, tzinfo=UTC),
        end_time=datetime(2026, 11, 3, tzinfo=UTC),
    )

    returned = False

    class Reader:
        def __init__(self, **kwargs):
            pass

        def list_instances(self, code, **kwargs):
            nonlocal returned
            if code == resignation_code and not returned:
                returned = True
                return ApprovalInstancePage(("resign-hist-1",), False, None)
            return ApprovalInstancePage((), False, None)

        def fetch_display_metadata(self, instance_code, approval_code):
            return ApprovalDisplayDetail(
                instance=resignation_detail, serial_number="202611020001", form_fields={}
            )

    monkeypatch.setattr(reads, "FeishuApprovalClient", Reader)
    resignation_job = AttendanceApprovalHistory.objects.get(approval_code=resignation_code)
    services.read_attendance_approval_history(resignation_job.pk)
    progress_mid = reads.approval_history_progress(resignation_code)
    assert progress_mid["state"] == "READING"
    assert progress_mid["discovered_count"] == 1
    assert progress_mid["pending_count"] == 1
    assert progress_mid["completed_count"] == 0

    read_row = AttendanceApprovalRead.objects.get(instance_code="resign-hist-1")
    services.read_attendance_approval(read_row.pk)
    progress_done = reads.approval_history_progress(resignation_code)
    assert progress_done["state"] == "COMPLETED"
    assert progress_done["completed_count"] == 1
    assert progress_done["pending_count"] == 0
    # Historical backfill never creates HR execution jobs or triggers Person writes.
    assert not ApprovalExecutionJob.objects.exists()
    assert ApprovalDisplayMetadata.objects.filter(instance_code="resign-hist-1").exists()


@pytest.mark.parametrize(
    "first,last,accepted",
    [
        ("2024-01-01", "2024-12-31", True),
        ("2024-01-01", "2025-01-01", False),
        ("0001-01-01", "0001-01-01", False),
        ("0001-01-02", "0001-01-02", True),
        ("9999-12-30", "9999-12-30", True),
        ("9999-12-31", "9999-12-31", False),
    ],
)
def test_backfill_uses_inclusive_calendar_days_and_rejects_overflow(
    source, settings, first, last, accepted
):
    from datetime import date

    from ninja.errors import HttpError
    from pydantic import ValidationError
    from tests.granular_helpers import (
        activate_granular_permissions,
        create_ready_actor,
        grant_operation,
    )

    from modules.integration.dto.approval_display import AttendanceApprovalBackfillIn

    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="backfill-range")
    grant_operation(person, "integration.view_approval_events")
    grant_operation(person, "hr.view_people")
    source.config.tenant, _ = FeishuTenant.objects.get_or_create(
        tenant_key=settings.FEISHU_ALLOWED_TENANT_KEYS[0]
    )
    source.config.save(update_fields=["tenant"])
    start, end = date.fromisoformat(first), date.fromisoformat(last)
    params = dict(start_date=start, through_date=end, approval_types=["LEAVE"])
    if accepted:
        payload = AttendanceApprovalBackfillIn(**params)
        result = services.backfill_attendance_approval_history(actor, **payload.model_dump())
        assert result["queued_count"] == 1
        job = AttendanceApprovalHistory.objects.get(pk=result["job_ids"][0])
        assert job.start_at.astimezone(reads.BEIJING).date() == start
        assert job.through_at.astimezone(reads.BEIJING).date() == end + timedelta(days=1)
        return
    with pytest.raises(ValidationError):
        AttendanceApprovalBackfillIn(**params)
    with pytest.raises(HttpError) as error:
        services.backfill_attendance_approval_history(actor, **params)
    assert error.value.status_code == 422
