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
from modules.integration.feishu.attendance_forms import LEAVE_CODE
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
    monkeypatch.setattr(reads, "_enqueue_read", lambda pk: None)
    monkeypatch.setattr(reads, "_enqueue_history", lambda pk: None)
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
    from dataclasses import replace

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
    assert len(calls) > 19
    assert calls[1][1]["page_token"] == "next"
    assert all(call[1]["end_time"] - call[1]["start_time"] <= timedelta(hours=10) for call in calls)
    assert {row.approval_code for row in AttendanceApprovalRead.objects.all()} == {LEAVE_CODE}
    assert AttendanceApprovalRead.objects.count() == 2
    assert not any("status" in args for _, args in calls)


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
