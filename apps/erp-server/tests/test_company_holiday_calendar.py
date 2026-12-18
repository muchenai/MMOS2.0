from datetime import UTC, date, datetime, timedelta
from unittest.mock import patch

import pytest
from django.core.exceptions import PermissionDenied
from ninja.errors import HttpError

from modules.audit.models import BusinessOperation
from modules.iam.models import User
from modules.integration import services as integration
from modules.organization import services
from modules.organization.models import CompanyCalendarDay, Organization
from test_holiday_calendar_adapter import annual_feed, install_transport

pytestmark = pytest.mark.django_db


@pytest.fixture
def data(settings, monkeypatch):
    from granular_helpers import create_ready_actor

    actor, _ = create_ready_actor(settings, suffix="holidays")
    actor.is_superuser = True
    actor.save(update_fields=["is_superuser"])
    company = Organization.objects.create(
        organization_code="HOL", organization_name="Holiday company", organization_type="COMPANY"
    )
    install_transport(monkeypatch, annual_feed())
    return actor, company


def preview(data, year=2026):
    actor, company = data
    return services.preview_holiday_calendar(actor, company_id=company.pk, year=year)


def apply(data, result, confirm_history=True):
    actor, company = data
    return services.apply_holiday_calendar(
        actor, company_id=company.pk, token=result["token"], confirm_history=confirm_history
    )


def test_full_year_generation_manual_priority_and_replay(data):
    actor, company = data
    manual = services.save_calendar_day(
        actor, company_id=company.pk, day=date(2026, 1, 1), is_working_day=True
    )
    result = preview(data)
    assert result["manual_count"] == 1
    assert result["changed_count"] == 364
    assert result["historical_effects"] is True
    with pytest.raises(HttpError) as failure:
        apply(data, result, confirm_history=False)
    assert failure.value.status_code == 422
    assert CompanyCalendarDay.objects.count() == 1
    saved = apply(data, result)
    assert saved["changed_count"] == 364
    assert CompanyCalendarDay.objects.count() == 365
    rows = {r.day.isoformat(): r for r in CompanyCalendarDay.objects.all()}
    assert rows["2026-01-01"].is_working_day is True
    assert rows["2026-01-01"].source == "MANUAL"
    assert rows["2026-01-04"].category == "MAKEUP"
    assert rows["2026-10-01"].holiday_name == "国庆节"
    assert rows["2026-10-10"].is_working_day is True
    assert rows["2026-10-12"].category == "WEEKDAY"
    assert rows["2026-10-11"].is_working_day is False
    assert rows["2026-01-01"].version == manual.version
    count = BusinessOperation.objects.count()
    services.save_calendar_day(
        actor,
        company_id=company.pk,
        day=date(2026, 1, 4),
        is_working_day=False,
        version=rows["2026-01-04"].version,
    )
    assert apply(data, result) == saved
    assert BusinessOperation.objects.count() == count + 1
    changed = CompanyCalendarDay.objects.get(company=company, day=date(2026, 1, 4))
    assert changed.source == "MANUAL"
    assert changed.is_working_day is False


def test_preview_rejects_tampering_wrong_actor_company_and_manual_staleness(data):
    actor, company = data
    result = preview(data)
    with pytest.raises(HttpError):
        apply(data, {"token": result["token"] + "tampered"})
    other, _ = data
    other_company = Organization.objects.create(
        organization_code="OTHER", organization_name="Other", organization_type="COMPANY"
    )
    with pytest.raises(HttpError):
        services.apply_holiday_calendar(other, company_id=other_company.pk, token=result["token"])
    from django.conf import settings

    from granular_helpers import create_ready_actor

    another, _ = create_ready_actor(settings, suffix="another-holiday")
    another.is_superuser = True
    another.save()
    with pytest.raises(HttpError):
        services.apply_holiday_calendar(another, company_id=company.pk, token=result["token"])
    services.save_calendar_day(
        actor, company_id=company.pk, day=date(2026, 2, 1), is_working_day=True
    )
    with pytest.raises(HttpError) as conflict:
        apply(data, result)
    assert conflict.value.status_code == 409
    assert CompanyCalendarDay.objects.count() == 1


def test_permissions_precede_network_and_inactive_actor_is_denied(data, monkeypatch):
    actor, company = data
    monkeypatch.setattr(integration, "fetch_holiday_calendar", lambda year: pytest.fail("network"))
    denied = User.objects.create_user(username="holiday-denied")
    with pytest.raises(PermissionDenied):
        services.preview_holiday_calendar(denied, company_id=company.pk, year=2026)
    actor.is_active = False
    actor.save()
    with pytest.raises(PermissionDenied):
        preview(data)


def test_expired_and_midnight_preview_are_rejected(data, monkeypatch):
    from modules.organization.use_cases import holiday_calendar

    result = preview(data)
    monkeypatch.setattr(holiday_calendar, "PREVIEW_TTL", -1)
    with pytest.raises(HttpError):
        apply(data, result)
    monkeypatch.setattr(holiday_calendar, "PREVIEW_TTL", 900)
    monkeypatch.setattr(holiday_calendar, "shanghai_today", lambda: date(2030, 1, 1))
    with pytest.raises(HttpError):
        apply(data, result)


def test_leap_year_unknown_year_and_failures_leave_existing_days(data, monkeypatch):
    feed = annual_feed(2028)
    import json

    from modules.integration.use_cases.holiday_calendar import _parse_feed

    monkeypatch.setattr(
        integration,
        "fetch_holiday_calendar",
        lambda year: _parse_feed(
            json.dumps(feed).encode(),
            2028,
            "https://raw.githubusercontent.com/NateScarlet/holiday-cn/master/2028.json",
        ),
    )
    result = preview(data, 2028)
    assert result["changed_count"] == 366
    apply(data, result)
    count = CompanyCalendarDay.objects.count()
    monkeypatch.setattr(
        integration,
        "fetch_holiday_calendar",
        lambda year: (_ for _ in ()).throw(
            integration.HolidayCalendarError("UNAVAILABLE_YEAR", "未发布")
        ),
    )
    with pytest.raises(HttpError):
        preview(data, 2029)
    assert CompanyCalendarDay.objects.count() == count
    with pytest.raises(HttpError):
        preview(data, True)


def test_noop_refresh_does_not_change_versions_or_audit(data):
    apply(data, preview(data))
    before = list(CompanyCalendarDay.objects.values_list("id", "version"))
    audits = BusinessOperation.objects.count()
    result = preview(data)
    assert result["changed_count"] == 0
    assert apply(data, result)["changed_count"] == 0
    assert list(CompanyCalendarDay.objects.values_list("id", "version")) == before
    assert BusinessOperation.objects.count() == audits


def test_payroll_verifies_mixed_day_sources_against_the_approved_month(data, monkeypatch, settings):
    actor, company = data
    first, last = date(2026, 12, 1), date(2026, 12, 31)
    initial = apply(data, preview(data))
    original = CompanyCalendarDay.objects.get(company=company, day=first)
    feed = annual_feed()
    feed["days"].append({"name": "元旦", "date": last.isoformat(), "isOffDay": True})
    install_transport(monkeypatch, feed)
    applied = apply(data, preview(data))
    assert applied["changed_count"] == 1 and preview(data)["changed_count"] == 0
    unchanged = CompanyCalendarDay.objects.get(pk=original.pk)
    assert unchanged.dataset_id == original.dataset_id and unchanged.version == original.version

    approved = {"source_ref": "approval", "calendar_digest": initial["digest"], "paid_dates": []}
    settings.PAYROLL_STATUTORY_PAID_CALENDAR = {"2026-12": approved}
    assert services.payroll_calendar_dates(first, last)[1] is None
    approved["calendar_digest"] = applied["digest"]
    assert services.payroll_calendar_dates(first, last)[1] == set()
    approved["paid_dates"] = [last.isoformat()]
    assert services.payroll_calendar_dates(first, last)[1] == {last}

    # A second revision changes a weekday. The first approval still names a real
    # applied snapshot, but it no longer describes the complete month.
    feed["days"].append({"name": "元旦", "date": "2026-12-30", "isOffDay": True})
    install_transport(monkeypatch, feed)
    updated = apply(data, preview(data))
    assert services.payroll_calendar_dates(first, last)[1] is None
    approved["calendar_digest"] = updated["digest"]
    assert services.payroll_calendar_dates(first, last)[1] == {last}
    services.save_calendar_day(
        actor,
        company_id=company.pk,
        day=first,
        is_working_day=original.is_working_day,
        version=original.version,
    )
    assert services.payroll_calendar_dates(first, last)[1] is None


def test_pinned_snapshot_and_post_fetch_permission_recheck(data, monkeypatch):
    actor, company = data
    result = preview(data)
    install_transport(monkeypatch, annual_feed() | {"papers": ["https://www.gov.cn/updated"]})
    newer = preview(data)
    assert newer["digest"] != result["digest"]
    apply(data, result)
    assert CompanyCalendarDay.objects.filter(dataset__digest=result["digest"]).count() == 365

    original = integration.fetch_holiday_calendar

    def revoke(year):
        fetched = original(year)
        User.objects.filter(pk=actor.pk).update(is_active=False)
        return fetched

    monkeypatch.setattr(integration, "fetch_holiday_calendar", revoke)
    with pytest.raises(PermissionDenied):
        preview(data)


def test_sync_default_off_grant_revocation_and_pending_history(data, monkeypatch, settings):
    from modules.organization.use_cases import holiday_calendar

    actor, company = data
    monkeypatch.setattr(holiday_calendar, "shanghai_today", lambda: date(2026, 10, 10))
    policy = services.calendar_sync_policy(actor, company_id=company.pk)
    assert policy["enabled"] is False
    policy = services.save_calendar_sync_policy(
        actor, company_id=company.pk, enabled=True, version=0
    )
    assert policy["granted_by_id"] == actor.pk
    result = services.refresh_company_holiday_calendar(company.pk, 2026, "test-run")
    assert result["changed_count"] == 61  # November and December only
    assert result["pending_count"] == 304
    assert not CompanyCalendarDay.objects.filter(day__month=10).exists()
    assert services.refresh_company_holiday_calendar(company.pk, 2026, "test-run") == result
    policy = services.calendar_sync_policy(actor, company_id=company.pk)
    assert policy["year_status"]["2026"]["pending_count"] == 304
    User.objects.filter(pk=actor.pk).update(is_active=False)
    with pytest.raises(PermissionDenied):
        services.refresh_company_holiday_calendar(company.pk, 2026, "revoked")
    assert CompanyCalendarDay.objects.count() == 61


def test_shanghai_boundary_does_not_depend_on_active_timezone():
    from django.utils import timezone

    from modules.organization.use_cases.holiday_calendar import shanghai_today

    with (
        timezone.override("America/New_York"),
        patch("django.utils.timezone.now", return_value=datetime(2026, 10, 31, 16, 1, tzinfo=UTC)),
    ):
        assert shanghai_today() == date(2026, 11, 1)


def test_calendar_invalidates_entire_month_once_per_report(data):
    from django.utils import timezone

    from modules.annotation import services as annotation
    from modules.annotation.models import (
        Customer,
        OperatingWeeklyReport,
        Project,
    )
    from modules.iam.models import UserPersonLink

    actor, company = data
    customer = Customer.objects.create(customer_code="HOL", customer_name="Holiday")
    project = Project.objects.create(
        project_code="HOL",
        project_name="Holiday",
        customer=customer,
        is_legacy=False,
        project_origin="HISTORICAL_IMPORT",
        pm=UserPersonLink.objects.get(user=actor).person,
    )
    reports = [
        OperatingWeeklyReport.objects.create(
            project=project,
            week_start=day,
            created_by=actor,
            first_submitted_at=timezone.now(),
            idempotency_key=str(day),
            request_digest="digest",
        )
        for day in [
            date(2026, 9, 18),
            date(2026, 9, 25),
            date(2026, 10, 2),
            date(2026, 10, 23),
            date(2026, 11, 6),
        ]
    ]
    annotation.invalidate_operating_calendar_months(company.pk, ["2026-10", "2026-10"])
    assert list(
        OperatingWeeklyReport.objects.order_by("week_start").values_list(
            "desired_version", flat=True
        )
    ) == [1, 2, 2, 2, 1]
    services.save_calendar_day(
        actor, company_id=company.pk, day=date(2026, 10, 30), is_working_day=False
    )
    assert list(
        OperatingWeeklyReport.objects.order_by("week_start").values_list(
            "desired_version", flat=True
        )
    ) == [1, 3, 3, 3, 1]
    assert len(reports) == 5


def test_calendar_api_authorizes_preview_apply_and_policy(data):
    from ninja.testing import TestClient

    from modules.organization.calendar_api import router

    actor, company = data
    client = TestClient(router)
    response = client.post(
        "/annual/preview", json={"company_id": company.pk, "year": 2026}, user=actor, auth=actor
    )
    assert response.status_code == 200
    result = response.json()
    assert result["changed_count"] == 365
    assert (
        client.post(
            "/annual/apply",
            json={"company_id": company.pk, "token": result["token"], "confirm_history": True},
            user=actor,
            auth=actor,
        ).status_code
        == 200
    )
    assert (
        client.get(f"/sync-policy?company_id={company.pk}", user=actor, auth=actor).json()[
            "enabled"
        ]
        is False
    )


def test_permission_revoked_in_database_during_fetch_fails_closed(data, monkeypatch):
    actor, company = data
    original = integration.fetch_holiday_calendar

    def revoke(year):
        feed = original(year)
        User.objects.filter(pk=actor.pk).update(is_superuser=False)
        return feed

    monkeypatch.setattr(integration, "fetch_holiday_calendar", revoke)
    with pytest.raises(PermissionDenied):
        preview(data)
    assert not CompanyCalendarDay.objects.filter(company=company).exists()


def test_manual_conversion_with_same_value_is_audited_without_recalculation(data, monkeypatch):
    from modules.annotation import services as annotation

    actor, company = data
    apply(data, preview(data))
    original = CompanyCalendarDay.objects.get(company=company, day=date(2026, 1, 4))
    monkeypatch.setattr(
        annotation,
        "invalidate_operating_calendar",
        lambda *args: pytest.fail("metadata-only recalc"),
    )
    row = services.save_calendar_day(
        actor,
        company_id=company.pk,
        day=original.day,
        is_working_day=True,
        version=original.version,
    )
    assert row.source == "MANUAL"
    assert row.version == original.version + 1
    audit = BusinessOperation.objects.filter(action="company_calendar.saved").latest("pk")
    assert audit.before == {"is_working_day": True, "source": "HOLIDAY_CN"}
    assert audit.after["source"] == "MANUAL"


def test_changed_source_with_identical_semantics_keeps_day_versions(data, monkeypatch):
    apply(data, preview(data))
    before = list(CompanyCalendarDay.objects.values_list("pk", "version", "dataset_id"))
    install_transport(monkeypatch, annual_feed() | {"papers": ["https://www.gov.cn/updated-paper"]})
    reviewed = preview(data)
    assert reviewed["changed_count"] == 0
    apply(data, reviewed)
    assert list(CompanyCalendarDay.objects.values_list("pk", "version", "dataset_id")) == before


def test_refresh_errors_are_observable_bounded_and_preserve_effective_days(data, monkeypatch):
    from modules.organization.models import CompanyCalendarRefreshRun

    actor, company = data
    apply(data, preview(data))
    services.save_calendar_sync_policy(actor, company_id=company.pk, enabled=True, version=0)
    versions = list(CompanyCalendarDay.objects.values_list("pk", "version"))
    monkeypatch.setattr(
        integration,
        "fetch_holiday_calendar",
        lambda year: (_ for _ in ()).throw(
            integration.HolidayCalendarError("DOWNLOAD_FAILED", "安全提示", retryable=True)
        ),
    )
    for _ in range(3):
        with pytest.raises(integration.HolidayCalendarError):
            services.refresh_company_holiday_calendar(company.pk, 2026, "bounded-retry")
    assert services.refresh_company_holiday_calendar(company.pk, 2026, "bounded-retry") == {
        "status": "FAILED",
        "error_code": "DOWNLOAD_FAILED",
    }
    assert CompanyCalendarRefreshRun.objects.get(idempotency_key="bounded-retry").attempts == 3
    status = services.calendar_sync_policy(actor, company_id=company.pk)["year_status"]["2026"]
    assert status["status"] == "FAILED"
    assert status["error_code"] == "DOWNLOAD_FAILED"
    assert list(CompanyCalendarDay.objects.values_list("pk", "version")) == versions


def test_refresh_rechecks_grant_version_after_network(data, monkeypatch):
    actor, company = data
    policy = services.save_calendar_sync_policy(
        actor, company_id=company.pk, enabled=True, version=0
    )
    original = integration.fetch_holiday_calendar

    def disable(year):
        feed = original(year)
        services.save_calendar_sync_policy(
            actor, company_id=company.pk, enabled=False, version=policy["version"]
        )
        return feed

    monkeypatch.setattr(integration, "fetch_holiday_calendar", disable)
    with pytest.raises(PermissionDenied):
        services.refresh_company_holiday_calendar(company.pk, 2026, "disable-midflight")
    assert not CompanyCalendarDay.objects.exists()


def test_per_company_granular_grant_is_revalidated(data, settings):
    from granular_helpers import activate_granular_permissions, grant_operation
    from modules.iam.models import UserPersonLink

    actor, company = data
    activate_granular_permissions()
    actor.is_superuser = False
    actor.save()
    person = UserPersonLink.objects.get(user=actor).person
    # 细粒度权限下工作日历使用独立的 organization.manage_operating_calendar，旧聚合码不再授权。
    legacy = grant_operation(person, "annotation.manage_operating_sources")
    with pytest.raises(PermissionDenied):
        services.save_calendar_sync_policy(actor, company_id=company.pk, enabled=True, version=0)
    legacy.delete()
    grant = grant_operation(person, "organization.manage_operating_calendar", "self")
    with pytest.raises(PermissionDenied):
        services.save_calendar_sync_policy(actor, company_id=company.pk, enabled=True, version=0)
    grant.scope = "all"
    grant.save()
    services.save_calendar_sync_policy(actor, company_id=company.pk, enabled=True, version=0)
    other = Organization.objects.create(
        organization_code="ungranted", organization_name="No opt-in", organization_type="COMPANY"
    )
    with pytest.raises(PermissionDenied):
        services.refresh_company_holiday_calendar(other.pk, 2026, "ungranted")
    grant.delete()
    with pytest.raises(PermissionDenied):
        services.refresh_company_holiday_calendar(company.pk, 2026, "revoked-grant")
    assert not CompanyCalendarDay.objects.exists()


def test_future_current_month_fill_requires_history_confirmation(data, monkeypatch):
    from modules.organization.use_cases import holiday_calendar

    monkeypatch.setattr(holiday_calendar, "shanghai_today", lambda: date(2026, 10, 1))
    reviewed = preview(data)
    assert next(c for c in reviewed["changes"] if c["day"] == "2026-10-30")["protected"] is True
    assert next(c for c in reviewed["changes"] if c["day"] == "2026-11-01")["protected"] is False
    with pytest.raises(HttpError) as failure:
        apply(data, reviewed, False)
    assert failure.value.status_code == 422
    assert not CompanyCalendarDay.objects.exists()


def test_manual_write_rejects_old_version_after_automatic_apply(data):
    actor, company = data
    apply(data, preview(data))
    row = CompanyCalendarDay.objects.get(day=date(2026, 10, 10))
    services.save_calendar_day(
        actor, company_id=company.pk, day=row.day, is_working_day=False, version=row.version
    )
    with pytest.raises(HttpError) as conflict:
        services.save_calendar_day(
            actor, company_id=company.pk, day=row.day, is_working_day=True, version=row.version
        )
    assert conflict.value.status_code == 409
    assert CompanyCalendarDay.objects.get(pk=row.pk).is_working_day is False


def test_scheduling_is_default_off_and_targets_current_next_year(data, settings, monkeypatch):
    from modules.organization.tasks import refresh_company_holiday_calendar_task
    from modules.organization.use_cases import holiday_calendar

    actor, company = data
    services.save_calendar_sync_policy(actor, company_id=company.pk, enabled=True, version=0)
    monkeypatch.setattr(holiday_calendar, "shanghai_today", lambda: date(2026, 10, 27))
    calls = []
    monkeypatch.setattr(
        refresh_company_holiday_calendar_task, "delay", lambda *args: calls.append(args)
    )
    assert settings.HOLIDAY_CALENDAR_REFRESH_ENABLED is False
    assert services.schedule_holiday_calendar_refresh() == 0
    assert calls == []
    settings.HOLIDAY_CALENDAR_REFRESH_ENABLED = True
    assert services.schedule_holiday_calendar_refresh() == 2
    assert calls == [
        (company.pk, 2026, "2026-10-27:2026:v1"),
        (company.pk, 2027, "2026-10-27:2027:v1"),
    ]


def test_unexpected_refresh_failure_has_safe_observable_status(data, monkeypatch):
    actor, company = data
    services.save_calendar_sync_policy(actor, company_id=company.pk, enabled=True, version=0)

    def broken(year):
        raise RuntimeError("private exception detail")

    monkeypatch.setattr(integration, "fetch_holiday_calendar", broken)
    with pytest.raises(RuntimeError):
        services.refresh_company_holiday_calendar(company.pk, 2026, "unexpected")
    status = services.calendar_sync_policy(actor, company_id=company.pk)["year_status"]["2026"]
    assert status["status"] == "FAILED"
    assert status["error_code"] == "REFRESH_FAILED"
    assert "private exception detail" not in str(status)


def test_worker_honors_global_scheduler_kill_switch(data, settings, monkeypatch):
    from modules.organization.tasks import refresh_company_holiday_calendar_task

    monkeypatch.setattr(
        services,
        "refresh_company_holiday_calendar",
        lambda *args: pytest.fail("disabled worker executed"),
    )
    settings.HOLIDAY_CALENDAR_REFRESH_ENABLED = False
    assert refresh_company_holiday_calendar_task.run(1, 2026, "queued-before-disable") == {
        "status": "DISABLED"
    }


@pytest.mark.parametrize("older_outcome", ["success", "failure"])
def test_superseded_refresh_attempt_cannot_publish_after_takeover(data, monkeypatch, older_outcome):
    from django.utils import timezone

    from modules.organization.models import CompanyCalendarRefreshRun, HolidayCalendarDataset
    from modules.organization.use_cases import holiday_calendar

    actor, company = data
    monkeypatch.setattr(holiday_calendar, "shanghai_today", lambda: date(2026, 10, 27))
    services.save_calendar_sync_policy(actor, company_id=company.pk, enabled=True, version=0)
    fetch_source = integration.fetch_holiday_calendar
    newer = {}
    fetches = 0

    def interleaved_fetch(year):
        nonlocal fetches
        fetches += 1
        feed = fetch_source(year)
        if fetches == 1:
            # A paused worker has exceeded its lease. The replacement finishes HTTP first.
            CompanyCalendarRefreshRun.objects.filter(idempotency_key="takeover").update(
                checked_at=timezone.now() - timedelta(minutes=6)
            )
            newer["result"] = services.refresh_company_holiday_calendar(
                company.pk, year, "takeover"
            )
            newer["run"] = CompanyCalendarRefreshRun.objects.values().get(
                idempotency_key="takeover"
            )
            newer["policy"] = services.calendar_sync_policy(actor, company_id=company.pk)
            newer["audits"] = BusinessOperation.objects.count()
            if older_outcome == "failure":
                raise integration.HolidayCalendarError(
                    "DOWNLOAD_FAILED", "旧请求失败", retryable=True
                )
            # The old response conflicts with the replacement on a future workday.
            feed["digest"] = "b" * 64
            feed["days"].append({"date": "2026-11-02", "name": "国庆节", "is_working_day": False})
        return feed

    monkeypatch.setattr(integration, "fetch_holiday_calendar", interleaved_fetch)
    if older_outcome == "failure":
        with pytest.raises(integration.HolidayCalendarError):
            services.refresh_company_holiday_calendar(company.pk, 2026, "takeover")
    else:
        assert services.refresh_company_holiday_calendar(company.pk, 2026, "takeover") == {
            "status": "SUPERSEDED"
        }
    assert (
        CompanyCalendarRefreshRun.objects.values().get(idempotency_key="takeover") == newer["run"]
    )
    assert newer["run"]["attempts"] == 2
    assert newer["run"]["status"] == "SUCCEEDED"
    assert services.calendar_sync_policy(actor, company_id=company.pk) == newer["policy"]
    assert BusinessOperation.objects.count() == newer["audits"]
    working = CompanyCalendarDay.objects.get(company=company, day=date(2026, 11, 2))
    assert working.is_working_day is True
    assert working.version == 1
    assert working.dataset.digest == newer["result"]["digest"]
    assert HolidayCalendarDataset.objects.count() == 1


@pytest.mark.parametrize("older_outcome", ["success", "failure"])
def test_old_grant_cannot_publish_over_reenabled_grant_success(data, monkeypatch, older_outcome):
    from modules.organization.models import CompanyCalendarRefreshRun
    from modules.organization.use_cases import holiday_calendar

    actor, company = data
    monkeypatch.setattr(holiday_calendar, "shanghai_today", lambda: date(2026, 10, 27))
    first = services.save_calendar_sync_policy(
        actor, company_id=company.pk, enabled=True, version=0
    )
    fetch_source = integration.fetch_holiday_calendar
    newer = {}
    fetches = 0

    def interleaved_fetch(year):
        nonlocal fetches
        fetches += 1
        feed = fetch_source(year)
        if fetches == 1:
            disabled = services.save_calendar_sync_policy(
                actor, company_id=company.pk, enabled=False, version=first["version"]
            )
            enabled = services.save_calendar_sync_policy(
                actor, company_id=company.pk, enabled=True, version=disabled["version"]
            )
            assert enabled["version"] == 3
            services.refresh_company_holiday_calendar(company.pk, year, "new-grant")
            newer["runs"] = list(CompanyCalendarRefreshRun.objects.order_by("pk").values())
            newer["policy"] = services.calendar_sync_policy(actor, company_id=company.pk)
            newer["audits"] = BusinessOperation.objects.count()
            if older_outcome == "failure":
                raise integration.HolidayCalendarError(
                    "DOWNLOAD_FAILED", "旧授权请求失败", retryable=True
                )
        return feed

    monkeypatch.setattr(integration, "fetch_holiday_calendar", interleaved_fetch)
    with pytest.raises(
        integration.HolidayCalendarError if older_outcome == "failure" else PermissionDenied
    ):
        services.refresh_company_holiday_calendar(company.pk, 2026, "old-grant")
    assert list(CompanyCalendarRefreshRun.objects.order_by("pk").values()) == newer["runs"]
    assert services.calendar_sync_policy(actor, company_id=company.pk) == newer["policy"]
    assert newer["policy"]["year_status"]["2026"]["status"] == "SUCCEEDED"
    assert BusinessOperation.objects.count() == newer["audits"]
    assert CompanyCalendarDay.objects.filter(version=1).count() == 61


@pytest.mark.parametrize("reenable", [False, True])
@pytest.mark.parametrize("older_outcome", ["success", "failure"])
def test_changed_grant_cancels_running_refresh_without_replacement(
    data, monkeypatch, reenable, older_outcome
):
    from modules.organization.models import CompanyCalendarRefreshRun

    actor, company = data
    first = services.save_calendar_sync_policy(
        actor, company_id=company.pk, enabled=True, version=0
    )
    fetch_source = integration.fetch_holiday_calendar
    cancelled = {}

    def change_grant(year):
        feed = fetch_source(year)
        disabled = services.save_calendar_sync_policy(
            actor, company_id=company.pk, enabled=False, version=first["version"]
        )
        assert disabled["year_status"]["2026"]["status"] == "CANCELLED"
        assert disabled["year_status"]["2026"]["error_code"] == "AUTHORIZATION_CHANGED"
        if reenable:
            services.save_calendar_sync_policy(
                actor, company_id=company.pk, enabled=True, version=disabled["version"]
            )
        cancelled["run"] = CompanyCalendarRefreshRun.objects.values().get(
            idempotency_key="cancel-no-replacement"
        )
        cancelled["policy"] = services.calendar_sync_policy(actor, company_id=company.pk)
        assert cancelled["run"]["status"] == "CANCELLED"
        assert cancelled["run"]["attempts"] == 1
        if older_outcome == "failure":
            raise integration.HolidayCalendarError("DOWNLOAD_FAILED", "旧请求失败", retryable=True)
        return feed

    monkeypatch.setattr(integration, "fetch_holiday_calendar", change_grant)
    with pytest.raises(
        integration.HolidayCalendarError if older_outcome == "failure" else PermissionDenied
    ):
        services.refresh_company_holiday_calendar(company.pk, 2026, "cancel-no-replacement")
    assert CompanyCalendarRefreshRun.objects.count() == 1
    assert (
        CompanyCalendarRefreshRun.objects.values().get(idempotency_key="cancel-no-replacement")
        == cancelled["run"]
    )
    assert services.calendar_sync_policy(actor, company_id=company.pk) == cancelled["policy"]
    assert not CompanyCalendarDay.objects.exists()


def test_annual_digest_after_december_only_correction(data, monkeypatch, settings):
    _, company = data
    start, end = date(2026, 1, 1), date(2026, 1, 31)
    first = apply(data, preview(data))
    january = {
        "source_ref": "synthetic",
        "calendar_digest": first["digest"],
        "paid_dates": ["2026-01-01"],
    }
    settings.PAYROLL_STATUTORY_PAID_CALENDAR = {"2026-01": january}
    assert services.payroll_calendar_dates(start, end)[1] == {start}
    feed = annual_feed()
    feed["days"].append({"name": "元旦", "date": "2026-12-31", "isOffDay": True})
    install_transport(monkeypatch, feed)
    next_preview = preview(data)
    january["calendar_digest"] = next_preview["digest"]
    assert services.payroll_calendar_dates(start, end)[1] is None
    january["calendar_digest"] = first["digest"]
    v2 = apply(data, next_preview)
    assert v2["changed_count"] == 1
    assert (
        CompanyCalendarDay.objects.get(day=date(2026, 12, 31), company=company).dataset.digest
        == v2["digest"]
    )
    assert preview(data)["changed_count"] == 0
    assert services.payroll_calendar_dates(start, end)[1] == {start}
    january["calendar_digest"] = v2["digest"]
    result = services.payroll_calendar_dates(start, end)
    assert result[1] == {start}
